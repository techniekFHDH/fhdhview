# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Uploaded schedules: the one on the display, and the one waiting for next week.

The waiting schedule replaces the other at the start of its first day.
"""

import asyncio
import hashlib
import logging
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlmodel import update
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.core.config import settings
from fhdhview.core.database import async_session
from fhdhview.models.upload import LastUpload, NextUpload, StoredUpload
from fhdhview.services.bundle import (
    MAX_BUNDLE_BYTES,
    MAX_XML_BYTES,
    Bundle,
    BundleError,
    read_bundle,
)
from fhdhview.services.posters.keys import film_key
from fhdhview.services.posters.resolver import install_images, trigger_refresh, utcnow
from fhdhview.services.screenwriter.importer import clean_title, import_sessions
from fhdhview.services.screenwriter.parser import XmlParseError, parse_screenwriter_xml
from fhdhview.services.screenwriter.schema import AAMPos

log = logging.getLogger(__name__)
CHECK_SECONDS = 20


class UploadError(Exception):
    """The file can't be used; the display stays as it was."""

    too_large = False


@dataclass
class Schedule:
    filename: str
    contents: bytes
    bundle: Bundle
    data: AAMPos

    @property
    def days(self) -> list[date]:
        return sorted({s.start.date() for s in self.data.sessions.root})

    @property
    def films(self) -> int:
        return len({film_key(s.title) for s in self.data.sessions.root})


def today() -> date:
    return datetime.now(ZoneInfo(settings.timezone)).date()


def read_schedule(name: str, contents: bytes) -> Schedule:
    """Blocking: check a ScreenWriter XML or a bundle (.zip) completely."""
    is_bundle = name.lower().endswith(".zip")
    if not is_bundle and not name.lower().endswith(".xml"):
        raise UploadError("File must be an XML file or a bundle (.zip)")
    if len(contents) > (MAX_BUNDLE_BYTES if is_bundle else MAX_XML_BYTES):
        error = UploadError("File too large")
        error.too_large = True
        raise error
    try:
        bundle = read_bundle(contents) if is_bundle else Bundle(xml=contents)
        return Schedule(name, contents, bundle, parse_screenwriter_xml(bundle.xml))
    except (BundleError, XmlParseError) as e:
        raise UploadError(str(e)) from e


async def release(session: AsyncSession, use: str) -> None:
    """No file is "live" or "waiting" any more."""
    await session.exec(update(StoredUpload).values({use: False}))


async def store(session: AsyncSession, schedule: Schedule, use: str) -> None:
    """List the file on /admin as the one in ``use``: "live" or "waiting"."""
    await release(session, use)
    key = hashlib.sha256(schedule.contents).hexdigest()[:32]
    old = await session.get(StoredUpload, key)
    days = schedule.days
    await session.merge(StoredUpload(
        id=key, filename=schedule.filename, contents=schedule.contents, size=len(schedule.contents),
        uploaded_at=old.uploaded_at if old else utcnow(),
        first_day=days[0] if days else None, last_day=days[-1] if days else None, films=schedule.films,
        live=use == "live" or bool(old and old.live), waiting=use == "waiting" or bool(old and old.waiting)))


async def put_live(session: AsyncSession, schedule: Schedule) -> int:
    """Replace the schedule on the display; returns the number of images installed."""
    # images before the schedule, so the display never shows a film without its image
    installed = 0
    if schedule.filename.lower().endswith(".zip"):
        titles = [clean_title(s.title) for s in schedule.data.sessions.root]
        installed = await install_images(session, titles, schedule.bundle.images, schedule.bundle.crops)
    await session.merge(LastUpload(
        id=1, filename=schedule.filename, xml=schedule.bundle.xml, uploaded_at=utcnow()))
    await store(session, schedule, "live")
    await import_sessions(schedule.data, session=session)
    trigger_refresh(retry=True)
    return installed


async def keep_for_later(session: AsyncSession, schedule: Schedule) -> NextUpload:
    days = schedule.days
    if not days:
        raise UploadError("There are no screenings in this file")
    if days[0] <= today():
        raise UploadError(
            f"This schedule already starts on {days[0]:%d-%m-%Y}, so it can't wait for next week. "
            "Use the upload for this week instead.")
    row = await session.merge(NextUpload(
        id=1, filename=schedule.filename, contents=schedule.contents,
        first_day=days[0], last_day=days[-1], films=schedule.films))
    await store(session, schedule, "waiting")
    await session.commit()
    return row


async def cancel_waiting(session: AsyncSession) -> None:
    row = await session.get(NextUpload, 1)
    if row:
        await session.delete(row)
    await release(session, "waiting")
    await session.commit()


async def activate_next(session: AsyncSession) -> bool:
    """Put the waiting schedule on the display when its first day has come."""
    row = await session.get(NextUpload, 1)
    if row is None or row.first_day > today():
        return False
    schedule = await asyncio.to_thread(read_schedule, row.filename, row.contents)
    await put_live(session, schedule)
    await cancel_waiting(session)
    log.info("The schedule %s is now on the display", schedule.filename)
    return True


async def activation_loop() -> None:
    while True:
        try:
            async with async_session() as session:
                await activate_next(session)
        except Exception:
            log.exception("Could not put the next schedule on the display, trying again")
        await asyncio.sleep(CHECK_SECONDS)
