# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Find, download and cache a poster (and a landscape still) for every film.

Posters, per film:

1. a manual override: ``<poster_dir>/overrides/<film-key>.jpg|png|webp``
2. the Filmhuis website, matched on ScreenWriter session id
3. the Filmhuis website, matched on title
4. the film's own page on the website (``/films/<film-key>``, or a slug from
   the ``/films`` list that differs only by noise words)
5. TMDB, only when ``TMDB_API_KEY`` is set; also without a series label
   ("... - Medieval Revival", "EDUCATIE: ...")

Stills (for the wide layout) come from a manual override in
``<poster_dir>/overrides/stills/``, else from the film's page on the website:
its first ``_st_`` still, else its preview image if that is landscape.

A film whose lookup fails keeps the image it already had. Images that came in a
bundle (see ``fhdhview.services.bundle``) were checked by a person, so a forced
refresh leaves them alone.

Images are cached in ``<poster_dir>`` (stills in ``stills/``) and served from
``/posters``, so the display never depends on the internet while running.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.core.config import settings
from fhdhview.models.poster import FilmImage, FilmPoster, FilmStill
from fhdhview.models.screening import Screening
from fhdhview.services.posters import http, images, tmdb, website
from fhdhview.services.posters.keys import film_key, keys_match, title_variants

log = logging.getLogger(__name__)

OVERRIDE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")
_lock = asyncio.Lock()
_tasks: set[asyncio.Task] = set()


@dataclass(frozen=True)
class Kind:
    name: str
    model: type[FilmImage]
    subdir: str            # below poster_dir, "" for posters
    height: int


def kinds() -> list[Kind]:
    out = [Kind("poster", FilmPoster, "", settings.poster_height)]
    if settings.stills_enabled:
        out.append(Kind("still", FilmStill, "stills", settings.still_height))
    return out


def poster_dir() -> Path:
    return Path(settings.poster_dir)


def image_dir(kind: Kind) -> Path:
    return poster_dir() / kind.subdir if kind.subdir else poster_dir()


def override_dir(kind: Kind | None = None) -> Path:
    base = poster_dir() / "overrides"
    return base / kind.subdir if kind and kind.subdir else base


def ensure_dirs() -> None:
    override_dir().mkdir(parents=True, exist_ok=True)
    (override_dir() / "stills").mkdir(parents=True, exist_ok=True)
    (poster_dir() / "stills").mkdir(parents=True, exist_ok=True)


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


@dataclass
class Film:
    key: str
    title: str
    session_ids: set[int] = field(default_factory=set)


@dataclass
class Found:
    source: str
    urls: list[str]          # tried in order until one downloads
    landscape: bool = False  # refuse portrait images (a preview used as a still)


class Lookup:
    """Blocking lookups for one refresh run; caches website film pages."""

    def __init__(self, index: website.WebsiteIndex | None) -> None:
        self.index = index
        self.pages: dict[str, website.WebsiteFilm | None] = {}

    def page(self, slug: str) -> website.WebsiteFilm | None:
        if slug not in self.pages:
            try:
                self.pages[slug] = website.fetch_film_page(settings.poster_website_url, slug)
            except Exception as e:  # noqa: BLE001
                log.warning("Poster: film page %r failed: %s", slug, e)
                self.pages[slug] = None
        return self.pages[slug]

    def website_film(self, film: Film) -> tuple[website.WebsiteFilm, str] | None:
        """The website's film card for this film, and how it was matched."""
        if self.index is None:
            return None
        for sid in sorted(film.session_ids):
            match = self.index.by_screening.get(sid)
            if match:
                return match, "session"
        for wf in self.index.films.values():
            if keys_match(film.key, wf.key) or keys_match(film.key, wf.slug):
                return wf, "title"
        return None

    def slugs(self, film: Film, card: tuple[website.WebsiteFilm, str] | None) -> list[str]:
        """Film pages to try: the card's, the title's, and listed slugs that match."""
        out = [card[0].slug if card else None]
        # the full title first, then without a series label ("EDUCATIE: ...")
        for key in dict.fromkeys([film.key, *map(film_key, title_variants(film.title))]):
            out.append(key)
            out += [s for s in (self.index.slugs if self.index else []) if keys_match(key, s)]
        return [s for s in dict.fromkeys(out) if s]

    def poster(self, film: Film) -> Found | None:
        card = self.website_film(film)
        if card and card[0].asset_path:
            return _found(card[0].asset_path, card[0].card_url, f"website:{card[1]}:{card[0].slug}")
        if self.index is not None:
            for slug in self.slugs(film, card):
                page = self.page(slug)
                if page and page.asset_path:
                    return _found(page.asset_path, page.card_url, f"website:page:{page.slug}")
        if settings.tmdb_api_key:
            for title in title_variants(film.title):
                try:
                    url = tmdb.find_poster_url(settings.tmdb_api_key, title)
                except Exception as e:  # noqa: BLE001
                    log.warning("Poster: TMDB lookup failed for %r: %s", title, e)
                    break
                if url:
                    return Found(source="tmdb", urls=[url])
        return None

    def still(self, film: Film) -> Found | None:
        if self.index is None:
            return None
        pages = [p for p in map(self.page, self.slugs(film, self.website_film(film))) if p]
        for page in pages:
            if page.still_path:
                return _found(page.still_path, page.still_url, f"website:page:{page.slug}")
        for page in pages:
            if page.preview_path:
                found = _found(page.preview_path, page.preview_url, f"website:preview:{page.slug}")
                found.landscape = True
                return found
        return None

    def find(self, kind: Kind, film: Film) -> Found | None:
        return self.poster(film) if kind.name == "poster" else self.still(film)


def _found(asset_path: str, fallback_url: str | None, source: str) -> Found:
    urls = [website.original_url(settings.poster_asset_base_url, asset_path)]
    if fallback_url:
        urls.append(fallback_url)
    return Found(source=source, urls=urls)


def find_override(key: str, kind: Kind | None = None) -> Path | None:
    for suffix in OVERRIDE_SUFFIXES:
        path = override_dir(kind) / f"{key}{suffix}"
        if path.is_file():
            return path
    return None


def download(found: Found, target: Path, height: int) -> str | None:
    """Blocking: fetch the first working URL into ``target``; returns that URL."""
    for url in found.urls:
        try:
            images.save_poster(http.get_bytes(url), target, height, landscape=found.landscape)
            return url
        except Exception as e:  # noqa: BLE001
            log.warning("Poster: download failed %s: %s", url, e)
    return None


def _needs_lookup(kind: Kind, film: Film, row: FilmImage | None, force: bool,
                  retry: bool = False) -> bool:
    override = find_override(film.key, kind)
    if override is not None:
        return row is None or row.source != "manual" or \
            datetime.fromtimestamp(override.stat().st_mtime, UTC).replace(tzinfo=None) > row.checked_at
    if row is None or (force and row.source != "bundle"):
        return True
    if row.file:
        return not (image_dir(kind) / row.file).is_file()
    return retry or utcnow() - row.checked_at > timedelta(hours=settings.poster_retry_hours)


async def schedule_films(session: AsyncSession) -> list[Film]:
    films: dict[str, Film] = {}
    for s in (await session.exec(select(Screening))).all():
        key = film_key(s.title)
        if key:
            films.setdefault(key, Film(key=key, title=s.title)).session_ids.add(s.session)
    return list(films.values())


async def _rows(session: AsyncSession, kind: Kind, keys: list[str]) -> dict[str, FilmImage]:
    model = kind.model
    result = await session.exec(select(model).where(col(model.key).in_(keys)))
    return {r.key: r for r in result.all()}


async def refresh_posters(session: AsyncSession, force: bool = False,
                          retry: bool = False) -> dict[str, int]:
    """Look up posters and stills for films in the schedule that don't have one yet.

    A failed lookup is repeated after ``poster_retry_hours``, or now with ``retry``.
    """
    async with _lock:
        ensure_dirs()
        films = await schedule_films(session)
        keys = [f.key for f in films]
        work: list[tuple[Kind, Film, FilmImage | None]] = []
        for kind in kinds():
            rows = await _rows(session, kind, keys)
            work += [(kind, f, rows.get(f.key)) for f in films
                     if _needs_lookup(kind, f, rows.get(f.key), force, retry)]

        stats = {"films": len(films), "checked": 0, "found": 0,
                 "stills_checked": 0, "stills_found": 0}
        if not work:
            return stats

        index: website.WebsiteIndex | None = None
        if any(find_override(f.key, k) is None for k, f, _ in work):
            try:
                index = await asyncio.to_thread(website.fetch_index, settings.poster_website_url)
            except Exception as e:  # noqa: BLE001
                log.warning("Poster: could not read the website: %s", e)
        lookup = Lookup(index)

        for kind, film, row in work:
            prefix = "" if kind.name == "poster" else "stills_"
            stats[prefix + "checked"] += 1
            target = image_dir(kind) / f"{film.key}.jpg"
            source, source_url = None, None
            override = find_override(film.key, kind)
            if override is not None:
                try:
                    await asyncio.to_thread(images.save_poster, override.read_bytes(), target, kind.height)
                    source, source_url = "manual", str(override)
                except Exception as e:  # noqa: BLE001
                    log.warning("Poster: override %s unusable: %s", override, e)
            if source is None:
                found = await asyncio.to_thread(lookup.find, kind, film)
                if found:
                    source_url = await asyncio.to_thread(download, found, target, kind.height)
                    source = found.source if source_url else None

            if row is None:
                row = kind.model(key=film.key, title=film.title, checked_at=utcnow())
            kept = source is None and row.file and (image_dir(kind) / row.file).is_file()
            row.title, row.checked_at = film.title, utcnow()
            if kept:
                # e.g. a forced refresh while the website is down: keep what we have
                log.warning("%s for %s not found again; keeping the one we have",
                            kind.name.capitalize(), film.title)
                source = row.source
            else:
                row.source, row.source_url = source, source_url
                row.file = target.name if source else None
            session.add(row)
            if source:
                stats[prefix + "found"] += 1
            log.info("%s %s: %s (%s)", kind.name.capitalize(),
                     "found" if source else "missing", film.title, source)
        await session.commit()
        return stats


def is_refreshing() -> bool:
    return _lock.locked()


async def install_images(session: AsyncSession, titles: list[str],
                         files: dict[str, dict[str, bytes]]) -> int:
    """Store checked JPEGs from a bundle (kind -> film key -> data) for these titles."""
    films = {film_key(t): t for t in titles}
    installed = 0
    async with _lock:
        ensure_dirs()
        for kind in kinds():
            wanted = {k: d for k, d in files.get(kind.name, {}).items() if k in films}
            rows = await _rows(session, kind, list(wanted))
            for key, data in wanted.items():
                target = image_dir(kind) / f"{key}.jpg"
                tmp = target.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(target)
                row = rows.get(key) or kind.model(key=key, title=films[key], checked_at=utcnow())
                row.title, row.checked_at = films[key], utcnow()
                row.file, row.source, row.source_url = target.name, "bundle", None
                session.add(row)
                installed += 1
        await session.commit()
    return installed


async def cached_files(session: AsyncSession) -> dict[str, dict[str, Path]]:
    """kind -> film key -> cached image, for the films in the schedule."""
    keys = [f.key for f in await schedule_films(session)]
    out: dict[str, dict[str, Path]] = {}
    for kind in kinds():
        rows = await _rows(session, kind, keys)
        paths = {k: image_dir(kind) / r.file for k, r in rows.items() if r.file}
        out[kind.name] = {k: p for k, p in sorted(paths.items()) if p.is_file()}
    return out


async def _run_refresh(force: bool = False, retry: bool = False) -> None:
    from fhdhview.core.database import async_session
    try:
        async with async_session() as session:
            await refresh_posters(session, force=force, retry=retry)
    except Exception:
        log.exception("Poster refresh failed")


def trigger_refresh(force: bool = False, retry: bool = False) -> None:
    """Start a refresh in the background (does nothing when posters are disabled)."""
    if not settings.posters_enabled:
        return
    task = asyncio.get_running_loop().create_task(_run_refresh(force, retry))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def refresh_loop() -> None:
    """Periodically retry films without a poster (e.g. added to the website later)."""
    while True:
        await _run_refresh()
        await asyncio.sleep(max(1, settings.poster_refresh_minutes) * 60)


async def image_urls(session: AsyncSession, titles: list[str]) -> dict[str, dict[str, str]]:
    """title -> {"poster": "/posters/...", "still": "/posters/stills/..."} for cached images."""
    keys = {t: film_key(t) for t in titles}
    out: dict[str, dict[str, str]] = {t: {} for t in titles}
    for kind in kinds():
        model = kind.model
        rows = (await session.exec(
            select(model).where(col(model.key).in_(set(keys.values())))
            .where(col(model.file).is_not(None))
        )).all()
        prefix = f"/posters/{kind.subdir}/" if kind.subdir else "/posters/"
        by_key = {r.key: f"{prefix}{r.file}?v={int(r.checked_at.timestamp())}" for r in rows}
        for t, k in keys.items():
            if k in by_key:
                out[t][kind.name] = by_key[k]
    return out
