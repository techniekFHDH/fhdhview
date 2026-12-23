# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Read film posters from the Filmhuis Den Haag website.

The website lists the programme as film cards. Each card links to
``/films/<slug>``, shows the film's poster (an asset named ``*_ps_*``) and
links every screening to the shop with ``data-screening-id``: the same
session id as in the ScreenWriter XML. That gives an exact screening ->
poster match. Film pages are used as a fallback for films not on the
homepage, through their ``og:image``.

Film pages also carry landscape stills (``*_st_*``), used by the wide layout.
Some pages (series, specials) only have a preview image (``og:image``) with
an arbitrary name; it is kept as a last resort for the still. The ``/films``
page lists every film's slug, which finds pages whose slug differs slightly
from the ScreenWriter title.

This reads HTML, so a redesign of the website can break it: every failure
is logged and leaves the display without posters, never broken.
"""

import base64
import binascii
import html
import logging
import re
import urllib.parse
from dataclasses import dataclass, field

from fhdhview.services.posters import http
from fhdhview.services.posters.keys import film_key

log = logging.getLogger(__name__)

_ARTICLE = re.compile(r"<article\b.*?</article>", re.DOTALL)
_SLUG = re.compile(r'href="/films/([a-z0-9-]+)"')
_ASSET = re.compile(r'/img/asset/([A-Za-z0-9_\-]+=*)\?([^"\'\s>]+)')
_TITLE = re.compile(r"<h[1-6][^>]*>\s*(.*?)\s*</h[1-6]>", re.DOTALL)
_SCREENING = re.compile(r'data-screening-id="(\d+)"')
_OG_IMAGE = re.compile(r'<meta\s+property="og:image"\s+content="([^"]+)"')
_OG_TITLE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]+)"')
# asset naming on the website: "<film>_ps_1.jpg" / "<film>_ps.jpg" = poster, "<film>_st_1.jpg" = still
_POSTER_NAME = re.compile(r"_ps(?=[_.\-])", re.IGNORECASE)
_STILL_NAME = re.compile(r"_st(?=[_.\-])", re.IGNORECASE)


@dataclass
class WebsiteFilm:
    slug: str
    title: str
    asset_path: str | None = None
    card_url: str | None = None
    still_path: str | None = None
    still_url: str | None = None
    stills: dict[str, str] = field(default_factory=dict)   # every still: path -> url, in page order
    preview_path: str | None = None    # og:image not named as a poster (often a still)
    preview_url: str | None = None
    screening_ids: set[int] = field(default_factory=set)

    @property
    def key(self) -> str:
        return film_key(self.title) or self.slug


@dataclass
class WebsiteIndex:
    films: dict[str, WebsiteFilm] = field(default_factory=dict)       # by slug
    by_screening: dict[int, WebsiteFilm] = field(default_factory=dict)
    slugs: list[str] = field(default_factory=list)                   # every film on /films


def decode_asset(token: str) -> str | None:
    """'YXNzZXRzL2Zqb3Jk...' -> 'assets/fjord_ps_1_jpg_sd-high.jpg'."""
    try:
        return base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None


def is_poster_asset(path: str | None) -> bool:
    """Named as a poster: required for film page images, which are often stills."""
    return path is not None and bool(_POSTER_NAME.search(path))


def is_still_asset(path: str | None) -> bool:
    return path is not None and bool(_STILL_NAME.search(path))


def is_card_poster(path: str | None) -> bool:
    """Programme cards show a portrait poster; accept any image not named as a still."""
    return path is not None and not _STILL_NAME.search(path)


def parse_homepage(page: str, base_url: str) -> WebsiteIndex:
    index = WebsiteIndex()
    for article in _ARTICLE.findall(page):
        slug_m = _SLUG.search(article)
        if not slug_m:
            continue
        slug = slug_m.group(1)
        film = index.films.get(slug)
        if film is None:
            title_m = _TITLE.search(article)
            title = html.unescape(re.sub(r"<[^>]+>", "", title_m.group(1))).strip() if title_m else slug
            film = index.films[slug] = WebsiteFilm(slug=slug, title=title)
        candidates = [(decode_asset(token), token, query) for token, query in _ASSET.findall(article)]
        # prefer an image named as a poster, else the card's own (portrait) image
        candidates.sort(key=lambda c: not is_poster_asset(c[0]))
        for path, token, query in candidates:
            if film.asset_path is None and is_card_poster(path):
                film.asset_path = path
                film.card_url = f"{base_url.rstrip('/')}/img/asset/{token}?{html.unescape(query)}"
        for sid in _SCREENING.findall(article):
            film.screening_ids.add(int(sid))
            index.by_screening[int(sid)] = film
    return index


def _largest_width(query: str) -> int:
    m = re.search(r"(?:^|&)w=(\d+)", query)
    return int(m.group(1)) if m else 0


def parse_film_page(page: str, slug: str, base_url: str = "") -> WebsiteFilm | None:
    """A film page: poster from its og:image, the first still (_st_1) in its largest size."""
    title_m = _OG_TITLE.search(page)
    title = html.unescape(title_m.group(1)).split("|")[0].strip() if title_m else slug
    film = WebsiteFilm(slug=slug, title=title)

    og = _OG_IMAGE.search(page)
    if og:
        asset_m = _ASSET.search(html.unescape(og.group(1)))
        path = decode_asset(asset_m.group(1)) if asset_m else None
        if is_poster_asset(path):
            film.asset_path, film.card_url = path, html.unescape(og.group(1))
        elif path:
            film.preview_path, film.preview_url = path, html.unescape(og.group(1))

    widths: dict[str, int] = {}
    for token, query in _ASSET.findall(page):
        path = decode_asset(token)
        if path is None or not is_still_asset(path):
            continue
        query = html.unescape(query)
        if path not in widths or _largest_width(query) > widths[path]:
            widths[path] = _largest_width(query)
            film.stills[path] = f"{base_url.rstrip('/')}/img/asset/{token}?{query}"
    if film.stills:
        film.still_path, film.still_url = next(iter(film.stills.items()))

    return film if film.asset_path or film.still_path or film.preview_path else None


def parse_film_list(page: str) -> list[str]:
    """The slugs of all films linked from a page (the /films overview)."""
    return list(dict.fromkeys(re.findall(r'href="(?:https?://[^"/]+)?/films/([a-z0-9-]+)"', page)))


def fetch_index(base_url: str) -> WebsiteIndex:
    page = http.get_text(base_url.rstrip("/") + "/")
    index = parse_homepage(page, base_url)
    try:
        index.slugs = parse_film_list(http.get_text(base_url.rstrip("/") + "/films"))
    except Exception as e:  # noqa: BLE001
        log.warning("Poster: could not read the film list: %s", e)
    log.info("Poster index: %d films, %d screenings on the website, %d films listed",
             len(index.films), len(index.by_screening), len(index.slugs))
    return index


def fetch_film_page(base_url: str, slug: str) -> WebsiteFilm | None:
    url = f"{base_url.rstrip('/')}/films/{urllib.parse.quote(slug)}"
    try:
        page = http.get_text(url)
    except http.NotFound:
        return None
    return parse_film_page(page, slug, base_url)


def original_url(asset_base_url: str, asset_path: str) -> str:
    return asset_base_url.rstrip("/") + "/" + urllib.parse.quote(asset_path)
