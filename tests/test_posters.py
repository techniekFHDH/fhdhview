# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import base64
import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from PIL import Image
from sqlmodel import select
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.core.config import settings
from fhdhview.models.enums import Screen
from fhdhview.models.poster import FilmPoster, FilmStill
from fhdhview.models.screening import Screening
from fhdhview.services.posters import crop, images, resolver, website, wikipedia
from fhdhview.services.posters.keys import film_key, keys_match, title_variants

BASE = "https://example.test"


def asset(path: str) -> str:
    return base64.urlsafe_b64encode(path.encode()).decode().rstrip("=")


def card(slug: str, title: str, asset_path: str, *screening_ids: int) -> str:
    times = "".join(
        f'<li><a href="{BASE}/shop?id={sid}" data-screening-id="{sid}"><time>20:00</time></a></li>'
        for sid in screening_ids
    )
    return f"""
    <article class="relative swiper-slide group">
      <a href="/films/{slug}" class="image-grain">
        <img src="/img/asset/{asset(asset_path)}?w=390&amp;h=520&amp;fit=crop-50-50&amp;s=abc">
      </a>
      <h5 class="text-underline-on-hover"> {title} </h5>
      <ul>{times}</ul>
    </article>"""


HOMEPAGE = "<html><body>" + "".join([
    card("fjord", "Fjord", "assets/fjord_ps_1_jpg_sd-high.jpg", 12072643, 12072715),
    card("dune-part-three", "Dune: Part Three", "assets/dune_ps_1.jpg", 12072493),
    card("persona-digitale-restauratie", "Persona", "assets/persona_ps_1.jpg"),
    card("still-only", "Still Only", "assets/still-only_st_1.jpg", 1),
    card("flesh-and-fuel", "Flesh and Fuel", "assets/fleshandfuel_ps.jpg", 2),
    card("the-masque-of-the-red-death", "The Masque of the Red Death", "assets/masque.jpg", 3),
]) + "</body></html>"


def image_bytes(width: int = 1984, height: int = 2834, mode: str = "RGB", fmt: str = "JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new(mode, (width, height), "red").save(buf, fmt)
    return buf.getvalue()


# ---------------------------------------------------------------- keys

@pytest.mark.parametrize("title,key", [
    ("Dune: Part Three", "dune-part-three"),
    ("L'Étranger - EN subs", "letranger"),
    ("Forêt ivre", "foret-ivre"),
    ("Fast & Furious", "fast-and-furious"),
    ("  Fjord  ", "fjord"),
])
def test_film_key(title, key):
    assert film_key(title) == key


@pytest.mark.parametrize("a,b,expected", [
    ("fjord", "fjord", True),
    ("persona", "persona-digitale-restauratie", True),
    ("moonlight", "moonlight-10th-anniversary-edition", True),
    ("mulan-epic-summer", "mulan", True),
    ("dune", "dune-part-three", False),      # a different film, not noise
    ("fjord", "", False),
])
def test_keys_match(a, b, expected):
    assert keys_match(a, b) is expected


# ---------------------------------------------------------------- website parsing

def test_parse_homepage():
    index = website.parse_homepage(HOMEPAGE, BASE)

    assert set(index.films) == {"fjord", "dune-part-three", "persona-digitale-restauratie", "still-only",
                                "flesh-and-fuel", "the-masque-of-the-red-death"}
    fjord = index.films["fjord"]
    assert fjord.title == "Fjord"
    assert fjord.asset_path == "assets/fjord_ps_1_jpg_sd-high.jpg"
    assert fjord.card_url.startswith(f"{BASE}/img/asset/")
    assert "&amp;" not in fjord.card_url
    assert index.by_screening[12072715] is fjord
    # a card that only has a still is not used as a poster
    assert index.films["still-only"].asset_path is None
    # "_ps.jpg" naming, and card images without any marker, are posters
    assert index.films["flesh-and-fuel"].asset_path == "assets/fleshandfuel_ps.jpg"
    assert index.films["the-masque-of-the-red-death"].asset_path == "assets/masque.jpg"


def test_parse_film_page():
    og = f"{BASE}/img/asset/{asset('assets/L-Etranger_ps_1.jpg')}?w=1200&amp;h=627&amp;s=x"
    page = (f'<meta property="og:title" content="L&#039;Étranger | Filmhuis Den Haag" />'
            f'<meta property="og:image" content="{og}" />')
    film = website.parse_film_page(page, "letranger")
    assert film is not None
    assert film.title == "L'Étranger"
    assert film.asset_path == "assets/L-Etranger_ps_1.jpg"

    # an og:image that is a still is not taken as the poster
    still = page.replace(asset("assets/L-Etranger_ps_1.jpg"), asset("assets/L-Etranger_st_1.jpg"))
    film = website.parse_film_page(still, "letranger")
    assert film is not None and film.asset_path is None
    assert website.parse_film_page("<html></html>", "letranger") is None


def test_parse_film_page_stills():
    def img(path, w, h):
        return f'<img src="/img/asset/{asset(path)}?fm=jpg&amp;w={w}&amp;h={h}&amp;s=x">'
    page = (img("assets/fjord_st_1.jpg", 768, 480) + img("assets/fjord_st_1.jpg", 1280, 800)
            + img("assets/fjord_st_2.jpg", 1600, 1000))
    film = website.parse_film_page(page, "fjord", BASE)
    assert film is not None
    assert film.still_path == "assets/fjord_st_1.jpg"           # the first still
    assert film.still_url.startswith(f"{BASE}/img/asset/") and "w=1280" in film.still_url


def test_original_url_quotes_path():
    url = website.original_url("https://bucket.test/", "assets/A b-(1).jpg")
    assert url == "https://bucket.test/assets/A%20b-%281%29.jpg"


# ---------------------------------------------------------------- resolver

@pytest.fixture
def posters(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated poster folder and fake network."""
    monkeypatch.setattr(settings, "poster_dir", str(tmp_path / "posters"))
    monkeypatch.setattr(settings, "tmdb_api_key", None)
    monkeypatch.setattr(website, "fetch_index", lambda base: website.parse_homepage(HOMEPAGE, BASE))
    monkeypatch.setattr(website, "fetch_film_page", lambda base, slug: None)
    downloads: list[str] = []

    def fake_get_bytes(url, headers=None):
        downloads.append(url)
        return image_bytes()

    monkeypatch.setattr(resolver.http, "get_bytes", fake_get_bytes)
    return tmp_path / "posters", downloads


def screening(session_id: int, title: str, minutes: int = 60) -> Screening:
    start = datetime.now(tz=ZoneInfo(settings.timezone)) + timedelta(minutes=minutes)
    return Screening(session=session_id, screen=Screen.ONE, complex_ident="FDH",
                     start=start, end=start + timedelta(hours=2), duration=7200,
                     title=title, rating=0, seats_total=100, seats_sold=0)


@pytest.mark.asyncio
async def test_refresh_matches_by_session_then_title(db_session: AsyncSession, posters):
    folder, downloads = posters
    db_session.add_all([
        screening(12072643, "Totally Different XML Title"),  # matched by session id
        screening(99, "Dune: Part Three"),                    # matched by title
        screening(98, "Persona"),                             # title + noise words in slug
        screening(97, "Unknown Film"),                        # not found
    ])
    await db_session.commit()

    stats = await resolver.refresh_posters(db_session)
    assert stats == {"films": 4, "checked": 4, "found": 3, "stills_checked": 4, "stills_found": 0}

    rows = {r.key: r for r in (await db_session.exec(select(FilmPoster))).all()}
    assert rows["totally-different-xml-title"].source == "website:session:fjord"
    assert rows["dune-part-three"].source == "website:title:dune-part-three"
    assert rows["persona"].source == "website:title:persona-digitale-restauratie"
    assert rows["unknown-film"].file is None

    # originals come from the asset bucket and are scaled down locally
    assert downloads[0].startswith(settings.poster_asset_base_url)
    with Image.open(folder / "dune-part-three.jpg") as img:
        assert img.height == settings.poster_height

    # a second run doesn't fetch anything again
    downloads.clear()
    stats = await resolver.refresh_posters(db_session)
    assert stats["checked"] == 0 and stats["stills_checked"] == 0 and downloads == []


@pytest.mark.asyncio
async def test_manual_override_wins(db_session: AsyncSession, posters):
    folder, downloads = posters
    db_session.add(screening(12072643, "Fjord"))
    await db_session.commit()
    (folder / "overrides").mkdir(parents=True)
    (folder / "overrides" / "fjord.png").write_bytes(image_bytes(700, 1000, "RGBA", "PNG"))

    await resolver.refresh_posters(db_session)

    row = (await db_session.exec(select(FilmPoster))).one()
    assert row.source == "manual"
    assert downloads == []
    with Image.open(folder / "fjord.jpg") as img:
        assert img.mode == "RGB"


@pytest.mark.asyncio
async def test_falls_back_to_card_image(db_session: AsyncSession, posters, monkeypatch):
    _folder, downloads = posters

    def flaky(url, headers=None):
        downloads.append(url)
        if url.startswith(settings.poster_asset_base_url):
            raise OSError("bucket unavailable")
        return image_bytes(390, 520)

    monkeypatch.setattr(resolver.http, "get_bytes", flaky)
    db_session.add(screening(12072643, "Fjord"))
    await db_session.commit()

    stats = await resolver.refresh_posters(db_session)
    assert stats["found"] == 1
    assert "/img/asset/" in downloads[-1]


@pytest.mark.asyncio
async def test_website_down_leaves_display_working(client, db_session: AsyncSession, posters, monkeypatch):
    def down(base):
        raise OSError("no internet")

    monkeypatch.setattr(website, "fetch_index", down)
    db_session.add(screening(1, "Fjord"))
    await db_session.commit()

    stats = await resolver.refresh_posters(db_session)
    assert stats["found"] == 0
    response = client.get("/api/screenings")
    assert response.status_code == 200
    assert response.json()[0]["poster"] is None


@pytest.mark.asyncio
async def test_api_returns_poster_url(client, db_session: AsyncSession, posters):
    db_session.add(screening(12072643, "Fjord - EN subs"))
    await db_session.commit()
    await resolver.refresh_posters(db_session)

    film = client.get("/api/screenings").json()[0]
    assert film["poster"].startswith("/posters/fjord.jpg?v=")


def test_admin_refresh_requires_auth(client):
    assert client.post("/admin/posters/refresh").status_code == 401


@pytest.mark.asyncio
async def test_stills_from_film_page(client, db_session: AsyncSession, posters, monkeypatch):
    folder, _downloads = posters
    page = website.WebsiteFilm(slug="fjord", title="Fjord", still_path="assets/fjord_st_1.jpg",
                               still_url=f"{BASE}/img/asset/x?w=1280")
    calls: list[str] = []

    def fake_page(base, slug):
        calls.append(slug)
        return page if slug == "fjord" else None

    monkeypatch.setattr(website, "fetch_film_page", fake_page)
    db_session.add_all([screening(12072643, "Fjord"), screening(5, "Fjord", minutes=200)])
    await db_session.commit()

    stats = await resolver.refresh_posters(db_session)
    assert stats["stills_found"] == 1
    assert calls == ["fjord"]                                    # pages fetched once per run
    with Image.open(folder / "stills" / "fjord.jpg") as img:
        assert img.height == settings.still_height

    film = client.get("/api/screenings").json()[0]
    assert film["poster"].startswith("/posters/fjord.jpg?v=")
    assert film["still"].startswith("/posters/stills/fjord.jpg?v=")


@pytest.mark.asyncio
async def test_stills_can_be_disabled(db_session: AsyncSession, posters, monkeypatch):
    monkeypatch.setattr(settings, "stills_enabled", False)
    db_session.add(screening(12072643, "Fjord"))
    await db_session.commit()
    stats = await resolver.refresh_posters(db_session)
    assert stats["found"] == 1 and stats["stills_checked"] == 0


@pytest.mark.parametrize("title, variants", [
    ("Fjord", ["Fjord"]),
    ("How to Train Your Dragon - Medieval Revival", ["How to Train Your Dragon - Medieval Revival",
                                                     "How to Train Your Dragon"]),
    ("STUDIO F presents: The Muppet Christmas Carol", ["STUDIO F presents: The Muppet Christmas Carol",
                                                       "The Muppet Christmas Carol"]),
    ("EDUCATIE: Midnight In Paris", ["EDUCATIE: Midnight In Paris", "Midnight In Paris"]),
    # a colon that is part of the film's name stays
    ("Dune: Part Three", ["Dune: Part Three"]),
    ("Fjord - EN subs", ["Fjord"]),
])
def test_title_variants(title, variants):
    assert title_variants(title) == variants


def test_parse_film_list():
    page = ('<a href="/films/fjord">Fjord</a><a href="https://example.test/films/a-knights-tale-met-voorgesprek">x</a>'
            '<a href="/films/fjord">again</a><a href="/agenda">no</a>')
    assert website.parse_film_list(page) == ["fjord", "a-knights-tale-met-voorgesprek"]


def test_film_page_preview_image():
    og = f"{BASE}/img/asset/{asset('assets/screenshot-2026-11-19.png')}?w=1200"
    film = website.parse_film_page(f'<meta property="og:image" content="{og}" />', "dragon", BASE)
    assert film is not None
    assert film.asset_path is None                      # not named as a poster
    assert film.preview_path == "assets/screenshot-2026-11-19.png"


def test_save_poster_landscape_only(tmp_path: Path):
    target = tmp_path / "still.jpg"
    images.save_poster(image_bytes(1600, 900), target, 480, landscape=True)
    with Image.open(target) as img:
        assert img.size == (853, 480)
    with pytest.raises(ValueError):
        images.save_poster(image_bytes(900, 1600), tmp_path / "portrait.jpg", 480, landscape=True)


def test_save_poster_large_jpeg_scaled(tmp_path: Path):
    target = tmp_path / "big.jpg"
    images.save_poster(image_bytes(8000, 11000), target, 600)
    with Image.open(target) as img:
        assert img.size == (436, 600)


@pytest.mark.asyncio
async def test_still_from_preview_on_listed_page(db_session: AsyncSession, posters, monkeypatch):
    """A series film: no still or poster on the website, only a landscape preview image
    on a page whose slug has an extra noise word."""
    folder, _downloads = posters
    index = website.parse_homepage(HOMEPAGE, BASE)
    index.slugs = ["the-court-jester-medieval-revival-en-subs"]
    monkeypatch.setattr(website, "fetch_index", lambda base: index)
    pages: list[str] = []

    def fake_page(base, slug):
        pages.append(slug)
        if slug == "the-court-jester-medieval-revival-en-subs":
            return website.WebsiteFilm(slug=slug, title="The Court Jester",
                                       preview_path="assets/screenshot.png", preview_url=f"{BASE}/img/asset/p")
        return None

    monkeypatch.setattr(website, "fetch_film_page", fake_page)
    monkeypatch.setattr(resolver.http, "get_bytes", lambda url, headers=None: image_bytes(1600, 900))
    db_session.add(screening(1, "The Court Jester - Medieval Revival"))
    await db_session.commit()

    stats = await resolver.refresh_posters(db_session)
    assert stats["stills_found"] == 1
    assert "the-court-jester-medieval-revival-en-subs" in pages
    row = (await db_session.exec(select(FilmStill))).one()
    assert row.source == "website:preview:the-court-jester-medieval-revival-en-subs"
    assert (folder / "stills" / row.file).is_file()


@pytest.mark.asyncio
async def test_portrait_preview_is_not_a_still(db_session: AsyncSession, posters, monkeypatch):
    monkeypatch.setattr(website, "fetch_film_page", lambda base, slug: website.WebsiteFilm(
        slug=slug, title="x", preview_path="assets/poster-without-marker.jpg", preview_url=None))
    monkeypatch.setattr(resolver.http, "get_bytes", lambda url, headers=None: image_bytes(900, 1600))
    db_session.add(screening(1, "Some Film"))
    await db_session.commit()
    stats = await resolver.refresh_posters(db_session)
    assert stats["stills_found"] == 0


@pytest.mark.asyncio
async def test_failed_forced_refresh_keeps_images(client, db_session: AsyncSession, posters, monkeypatch):
    db_session.add(screening(12072643, "Fjord"))
    await db_session.commit()
    assert (await resolver.refresh_posters(db_session))["found"] == 1

    def down(base):
        raise OSError("no internet")

    monkeypatch.setattr(website, "fetch_index", down)
    stats = await resolver.refresh_posters(db_session, force=True)
    assert stats["found"] == 1
    assert client.get("/api/screenings").json()[0]["poster"].startswith("/posters/fjord.jpg")


@pytest.mark.asyncio
async def test_tmdb_tries_title_without_series_label(db_session: AsyncSession, posters, monkeypatch):
    monkeypatch.setattr(settings, "tmdb_api_key", "key")
    asked: list[str] = []

    def fake_tmdb(key, title):
        asked.append(title)
        return "https://image.tmdb.test/p.jpg" if title == "The Court Jester" else None

    monkeypatch.setattr(resolver.tmdb, "find_poster_url", fake_tmdb)
    db_session.add(screening(1, "The Court Jester - Medieval Revival"))
    await db_session.commit()
    stats = await resolver.refresh_posters(db_session)
    assert stats["found"] == 1
    assert asked == ["The Court Jester - Medieval Revival", "The Court Jester"]


@pytest.mark.asyncio
async def test_retry_repeats_a_recent_failure(db_session: AsyncSession, posters):
    db_session.add(screening(97, "Unknown Film"))
    await db_session.commit()
    assert (await resolver.refresh_posters(db_session))["checked"] == 1
    assert (await resolver.refresh_posters(db_session))["checked"] == 0
    assert (await resolver.refresh_posters(db_session, retry=True))["checked"] == 1


@pytest.mark.asyncio
async def test_film_page_is_found_without_series_label(db_session: AsyncSession, posters, monkeypatch):
    def page(base, slug):
        if slug == "midnight-in-paris":
            return website.WebsiteFilm(slug=slug, title="Midnight in Paris", asset_path="assets/m_ps_1.jpg")
        return None

    monkeypatch.setattr(website, "fetch_film_page", page)
    db_session.add(screening(1, "EDUCATIE: Midnight In Paris"))
    await db_session.commit()
    assert (await resolver.refresh_posters(db_session))["found"] == 1


# ---------------------------------------------------------------- crops and other pictures

def test_crop_follows_the_faces():
    assert crop.best_position([], 720, 480) is None
    high = crop.best_position([(300, 20, 80, 100, .9)], 720, 480)
    low = crop.best_position([(300, 370, 80, 100, .9)], 720, 480)
    assert high is not None and low is not None and high <= 10 and low >= 85
    assert crop.best_position([(300, 20, 80, 100, .9)], 2000, 400) is None   # already a strip


def test_next_crop_goes_around():
    seen, position = [], None
    for _ in range(12):
        position = crop.next_position(position, 45)
        seen.append(position)
    assert seen[0] == 45 and set(seen) == {0, 20, 45, 60, 80, 100} and seen[:6] == seen[6:]


def test_picture_without_faces_keeps_the_default(tmp_path):
    path = tmp_path / "x.jpg"
    path.write_bytes(image_bytes(720, 480))
    assert crop.auto_position(path, "still") == (45 if crop.available() else None)


@pytest.mark.asyncio
async def test_change_crop_and_picture(db_session: AsyncSession, client, posters, monkeypatch):
    _, downloads = posters
    stills = {f"assets/fjord_st_{i}.jpg": f"{BASE}/img/{i}" for i in (1, 2, 3)}
    monkeypatch.setattr(resolver, "_options", {})
    monkeypatch.setattr(website, "fetch_film_page", lambda base, slug: website.WebsiteFilm(
        slug=slug, title="Fjord", still_path="assets/fjord_st_1.jpg", still_url=f"{BASE}/img/1", stills=stills)
        if slug == "fjord" else None)
    db_session.add(screening(500, "Fjord", minutes=1))
    await db_session.commit()
    await resolver.refresh_posters(db_session)
    auth = ("username", settings.api_password or "")

    def post(path, title="Fjord"):
        return client.post(path, auth=auth, json={"title": title})

    def shown():
        return client.get("/admin/schedule", auth=auth).json()[0]

    first = shown()
    crops = set()
    for _ in range(6):
        assert post("/admin/crop").status_code == 200
        crops.add(shown()["crop"])
    assert len(crops) == 6 and shown()["still"] == first["still"]

    assert post("/admin/picture").json() == {"number": 2, "count": 4}   # 3 stills and the poster
    assert "fjord_st_2" in downloads[-1] and shown()["still"] != first["still"]
    await resolver.refresh_posters(db_session, force=True)              # a choice is kept
    row = (await db_session.exec(select(FilmStill))).one()
    await db_session.refresh(row)
    assert row.source == "chosen" and row.source_url is not None and "fjord_st_2" in row.source_url
    assert [post("/admin/picture").json()["number"] for _ in range(3)] == [3, 4, 1]

    assert post("/admin/picture", "Nope").status_code == 404
    assert client.post("/admin/crop", json={"title": "Fjord"}).status_code == 401


def test_wikipedia_finds_dutch_titles_through_wikidata(monkeypatch):
    def get_text(url):
        if "wbsearchentities" in url:
            return json.dumps({"search": [
                {"id": "Q1", "description": "2020 film", "match": {"text": "Klaras Kerst"}},
                {"id": "Q2", "description": "2020 film", "match": {"text": "Klaras Kerstfeest 2"}},
                {"id": "Q3", "description": "book", "match": {"text": "Klaras Kerst"}}]})
        if "wbgetentities" in url:
            assert "ids=Q1&" in url
            return json.dumps({"entities": {"Q1": {"sitelinks": {"enwiki": {"title": "Klara"}}}}})
        if "titles=Klara" in url:
            return json.dumps({"query": {"pages": [{"title": "Klara", "original": {"source": "https://up/k.jpg?x"}}]}})
        return "{}"

    monkeypatch.setattr(wikipedia.http, "get_text", get_text)
    assert wikipedia.find_images("EDUCATIE: Klaras Kerst") == ["https://up/k.jpg"]


def test_wikipedia_takes_only_films_with_this_title():
    def page(index, title, description, image=True):
        return {"index": index, "title": title, "description": description,
                **({"original": {"source": f"https://up/{index}.jpg?utm=1"}} if image else {})}

    data = json.dumps({"query": {"pages": [
        page(4, "Nosferatu (1922 film)", "1922 German film"), page(1, "Nosferatu (2024 film)", "Film by Robert Eggers"),
        page(2, "Nosferatu (soundtrack)", "2024 soundtrack album"), page(3, "Nosferatu in Venice", "1988 film"),
        page(5, "Nosferatu", "Horror film", image=False)]}})
    assert wikipedia.parse_search(data, "Nosferatu") == ["https://up/1.jpg", "https://up/4.jpg"]
    assert wikipedia.parse_search('{"batchcomplete": true}', "Filmclub") == []


@pytest.mark.asyncio
async def test_fetch_picture_for_a_film_that_is_not_on_the_website(
        db_session: AsyncSession, client, posters, monkeypatch):
    monkeypatch.setattr(resolver, "_options", {})
    asked = []

    def find_images(title):
        asked.append(title)
        return ["https://up/muppets.jpg"] if "Muppet" in title else []

    monkeypatch.setattr(wikipedia, "find_images", find_images)
    muppets = "STUDIO F presents: The Muppet Christmas Carol"
    db_session.add_all([screening(500, muppets, minutes=1), screening(501, "Filmclub editie dec", minutes=2)])
    await db_session.commit()
    await resolver.refresh_posters(db_session)
    assert asked == []                                  # never by itself
    auth = ("username", settings.api_password or "")

    def fetch(title):
        return client.post("/admin/picture", auth=auth, json={"title": title})

    assert client.get("/admin/schedule", auth=auth).json()[0]["still"] is None
    assert fetch(muppets).json() == {"number": 1, "count": 1}
    assert client.get("/admin/schedule", auth=auth).json()[0]["still"]
    assert fetch(muppets).json()["detail"] == "No other picture found"
    assert fetch("Filmclub editie dec").json()["detail"].startswith("No picture found")

    def own(data, title="Filmclub editie dec", login=auth):
        return client.post("/admin/picture/own", auth=login, data={"title": title}, files={"file": ("a.png", data)})

    assert own(image_bytes(900, 500), login=None).status_code == 401
    assert own(b"no picture").status_code == 422
    assert own(image_bytes(900, 500), title="Nope").status_code == 404
    assert client.get("/admin/schedule", auth=auth).json()[1]["still"] is None
    assert own(image_bytes(900, 500)).status_code == 200
    still = client.get("/admin/schedule", auth=auth).json()[1]["still"]
    assert still
    await resolver.refresh_posters(db_session, force=True)      # it stays
    assert client.get("/admin/schedule", auth=auth).json()[1]["still"] == still


def test_frontend_is_revalidated(client):
    assert client.get("/static/info.js").headers["cache-control"] == "no-cache"
    assert client.get("/info").headers["cache-control"] == "no-cache"
    assert "no-cache" not in client.get("/api/screenings").headers.get("cache-control", "")
