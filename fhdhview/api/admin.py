# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import (
    APIRouter,
    Body,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy.orm import load_only
from sqlmodel import col, func, select
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.api.deps import check_auth, get_session
from fhdhview.api.screenings import read_with_images
from fhdhview.core.config import settings
from fhdhview.models.screening import RemovedScreening, Screening
from fhdhview.models.upload import LastUpload, NextUpload, StoredUpload
from fhdhview.schemas.screening import ScreeningPreview
from fhdhview.services.bundle import (
    write_bundle,
)
from fhdhview.services.posters.resolver import (
    cached_files,
    crop_positions,
    is_refreshing,
    other_crop,
    other_picture,
    own_picture,
    refresh_posters,
    schedule_films,
)
from fhdhview.services.schedule import (
    Schedule,
    UploadError,
    cancel_waiting,
    keep_for_later,
    put_live,
    read_schedule,
    today,
)
from fhdhview.services.screenwriter.parser import (
    without_sessions,
)
from fhdhview.services.updates import request_update, update_status

BASE_DIR = Path(__file__).resolve().parent.parent
MAX_IMAGE_BYTES = 25 * 1024 * 1024

router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    dependencies=[Depends(check_auth)]
)

@router.get("", response_class=FileResponse)
async def upload_form():
    return FileResponse(BASE_DIR / "html" / "upload.html")


async def _read_upload(file: UploadFile) -> Schedule:
    # check everything first, so a bad file leaves the display as it was
    try:
        return await asyncio.to_thread(read_schedule, file.filename or "", await file.read())
    except UploadError as e:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE if e.too_large
            else status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e


@router.post("/upload", response_class=JSONResponse)
async def upload_file(
    file: UploadFile = File(...),
    ask: bool = False,
    session: AsyncSession = Depends(get_session)
):
    """Replace the schedule on the display with a ScreenWriter XML or a bundle (.zip).

    With ``ask``, a schedule that starts later is refused with 409, because the
    display would be empty until then.
    """
    schedule = await _read_upload(file)
    if ask and schedule.days and schedule.days[0] > today():
        raise HTTPException(status.HTTP_409_CONFLICT, f"{schedule.days[0]:%d-%m-%Y}")
    installed = await put_live(session, schedule)
    return JSONResponse(content={
        "filename": schedule.filename, "size": len(schedule.contents), "images": installed})


@router.post("/next", response_class=JSONResponse)
async def upload_next(file: UploadFile = File(...), session: AsyncSession = Depends(get_session)):
    """Keep a schedule until its first day; it then replaces the one on the display."""
    try:
        row = await keep_for_later(session, await _read_upload(file))
    except UploadError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    return JSONResponse(content={"filename": row.filename, "first_day": row.first_day.isoformat()})


@router.delete("/next")
async def cancel_next(session: AsyncSession = Depends(get_session)):
    await cancel_waiting(session)
    return {"ok": True}


@router.get("/uploads")
async def list_uploads(session: AsyncSession = Depends(get_session)):
    """Every uploaded file that has not been deleted, newest week first."""
    fields = ("id", "filename", "size", "uploaded_at", "first_day", "last_day", "films", "live", "waiting")
    query = select(StoredUpload).options(load_only(*(getattr(StoredUpload, f) for f in fields)))   # not the contents
    rows = (await session.exec(query)).all()
    rows = sorted(rows, key=lambda r: (r.first_day or date.min, r.uploaded_at), reverse=True)
    return [{f: getattr(r, f) for f in fields} for r in rows]


async def _stored(session: AsyncSession, upload_id: str) -> StoredUpload:
    row = await session.get(StoredUpload, upload_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This file has already been deleted")
    return row


@router.get("/uploads/{upload_id}")
async def download_upload(upload_id: str, session: AsyncSession = Depends(get_session)):
    row = await _stored(session, upload_id)
    return Response(row.contents, media_type="application/octet-stream", headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(row.filename)}"})


@router.delete("/uploads/{upload_id}")
async def delete_upload(upload_id: str, session: AsyncSession = Depends(get_session)):
    row = await _stored(session, upload_id)
    if row.live or row.waiting:
        raise HTTPException(status.HTTP_409_CONFLICT, "This file is in use")
    await session.delete(row)
    await session.commit()
    return {"ok": True}


@router.get("/status", response_class=JSONResponse)
async def schedule_status(session: AsyncSession = Depends(get_session)):
    """What is on the display now, and which films have no image at all."""
    last = await session.get(LastUpload, 1)
    upcoming = await session.get(NextUpload, 1)
    first, final = (await session.exec(select(func.min(Screening.start), func.max(Screening.start)))).one()
    films = await schedule_films(session)
    files = await cached_files(session)
    have = {key for by_key in files.values() for key in by_key}
    return JSONResponse(content={
        "filename": last.filename if last else None,
        "films": len(films),
        "missing": sorted(f.title for f in films if f.key not in have),
        "checking": is_refreshing(),
        "first_day": first.date().isoformat() if first else None,
        "last_day": final.date().isoformat() if final else None,
        "next": {
            "filename": upcoming.filename,
            "films": upcoming.films,
            "first_day": upcoming.first_day.isoformat(),
            "last_day": upcoming.last_day.isoformat(),
        } if upcoming else None,
    })


@router.get("/preview", response_class=FileResponse)
async def preview_page():
    """The whole schedule, all days below each other, as it looks on the display."""
    return FileResponse(BASE_DIR / "html" / "preview.html", headers={"Cache-Control": "no-cache"})


@router.get("/schedule", response_model=list[ScreeningPreview])
async def whole_schedule(session: AsyncSession = Depends(get_session)) -> list[ScreeningPreview]:
    screenings = (await session.exec(select(Screening).order_by(col(Screening.start)))).all()
    removed = await removed_ids(session)
    return [
        ScreeningPreview(**read.model_dump(), session=s.session, removed=s.session in removed)
        for s, read in zip(screenings, await read_with_images(session, screenings), strict=True)
    ]


async def removed_ids(session: AsyncSession) -> set[int]:
    return set((await session.exec(select(RemovedScreening.session))).all())


@router.post("/remove")
async def remove_screening(
    screening: int = Body(), removed: bool = Body(), session: AsyncSession = Depends(get_session)
):
    """Take one screening off the display and out of the bundle, or put it back."""
    row = await session.get(RemovedScreening, screening)
    if removed and row is None:
        known = await session.exec(select(Screening).where(Screening.session == screening))
        if known.first() is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "This screening is not in the schedule")
        session.add(RemovedScreening(session=screening))
    elif not removed and row is not None:
        await session.delete(row)
    await session.commit()
    return {"ok": True}


@router.get("/update")
async def get_update_status():
    """Whether this server can update itself, and how the last update went."""
    return update_status()


@router.post("/update", status_code=status.HTTP_202_ACCEPTED)
async def start_update():
    """Ask the server to install the newest version from GitHub."""
    if not request_update():
        raise HTTPException(status.HTTP_409_CONFLICT, "Updating is not set up on this server")
    return update_status()


@router.post("/crop")
async def change_crop(title: str = Body(embed=True), session: AsyncSession = Depends(get_session)):
    """Show another part of a film's picture."""
    try:
        await other_crop(session, title)
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    return {"ok": True}


@router.post("/picture")
async def change_picture(title: str = Body(embed=True), session: AsyncSession = Depends(get_session)):
    """Use the next picture of a film from the website."""
    try:
        number, count = await other_picture(session, title)
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    except OSError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "Could not reach the website") from e
    return {"number": number, "count": count}


@router.post("/picture/own")
async def upload_picture(
    title: str = Form(), file: UploadFile = File(...), session: AsyncSession = Depends(get_session)
):
    """Use a picture from the user's computer for a film."""
    data = await file.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "This picture is too large (25 MB at most)")
    try:
        await own_picture(session, title, data)
    except LookupError as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from e
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from e
    return {"ok": True}


@router.get("/bundle")
async def download_bundle(session: AsyncSession = Depends(get_session)):
    """The current schedule and its images as one file, for the live server."""
    last = await session.get(LastUpload, 1)
    if last is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Upload a schedule first")
    if is_refreshing():
        raise HTTPException(status.HTTP_409_CONFLICT, "Still looking for images, try again in a minute")
    if not await schedule_films(session):
        raise HTTPException(status.HTTP_409_CONFLICT, "Every screening has been removed")
    xml = without_sessions(last.xml, await removed_ids(session))
    files = await cached_files(session)
    crops = await crop_positions(session, sorted({key for by_key in files.values() for key in by_key}))
    data = await asyncio.to_thread(write_bundle, xml, files, crops)
    name = f"filmhuis-{datetime.now(ZoneInfo(settings.timezone)):%Y-%m-%d-%H%M}.zip"
    return Response(data, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.post("/posters/refresh", response_class=JSONResponse)
async def refresh_poster_cache(
    force: bool = False,
    session: AsyncSession = Depends(get_session)
):
    """Look up posters now; ``force=true`` also re-fetches films that already have one."""
    stats = await refresh_posters(session, force=force, retry=True)
    return JSONResponse(content=stats)
