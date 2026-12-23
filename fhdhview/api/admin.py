# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Body, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlmodel import col, select
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.api.deps import check_auth, get_session
from fhdhview.api.screenings import read_with_images
from fhdhview.core.config import settings
from fhdhview.models.screening import RemovedScreening, Screening
from fhdhview.models.upload import LastUpload
from fhdhview.schemas.screening import ScreeningPreview
from fhdhview.services.bundle import (
    MAX_BUNDLE_BYTES,
    MAX_XML_BYTES,
    Bundle,
    BundleError,
    read_bundle,
    write_bundle,
)
from fhdhview.services.posters.resolver import (
    cached_files,
    crop_positions,
    install_images,
    is_refreshing,
    other_crop,
    other_picture,
    refresh_posters,
    schedule_films,
    trigger_refresh,
    utcnow,
)
from fhdhview.services.screenwriter.importer import clean_title, import_sessions
from fhdhview.services.screenwriter.parser import (
    XmlParseError,
    parse_screenwriter_xml,
    without_sessions,
)
from fhdhview.services.updates import request_update, update_status

BASE_DIR = Path(__file__).resolve().parent.parent

router = APIRouter(
    prefix="/admin",
    tags=["Admin"],
    dependencies=[Depends(check_auth)]
)

@router.get("", response_class=FileResponse)
async def upload_form():
    return FileResponse(BASE_DIR / "html" / "upload.html")


@router.post("/upload", response_class=JSONResponse)
async def upload_file(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session)
):
    """A ScreenWriter XML, or a bundle (.zip) made with ``GET /admin/bundle``."""
    name = file.filename or ""
    is_bundle = name.lower().endswith(".zip")
    if not is_bundle and not name.lower().endswith(".xml"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="File must be an XML file or a bundle (.zip)"
        )

    contents = await file.read()
    if len(contents) > (MAX_BUNDLE_BYTES if is_bundle else MAX_XML_BYTES):
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large"
        )

    # check everything first, so a bad file leaves the display as it was
    try:
        bundle = await asyncio.to_thread(read_bundle, contents) if is_bundle else Bundle(xml=contents)
        aampos = parse_screenwriter_xml(bundle.xml)
    except (BundleError, XmlParseError) as e:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(e)
        )

    # images before the schedule, so the display never shows a film without its image
    installed = 0
    if is_bundle:
        titles = [clean_title(s.title) for s in aampos.sessions.root]
        installed = await install_images(session, titles, bundle.images, bundle.crops)
    await session.merge(LastUpload(id=1, filename=name, xml=bundle.xml, uploaded_at=utcnow()))
    await import_sessions(aampos, session=session)
    trigger_refresh(retry=True)

    return JSONResponse(content={"filename": name, "size": len(contents), "images": installed})


@router.get("/status", response_class=JSONResponse)
async def schedule_status(session: AsyncSession = Depends(get_session)):
    """What is on the display now, and which films have no image at all."""
    last = await session.get(LastUpload, 1)
    films = await schedule_films(session)
    files = await cached_files(session)
    have = {key for by_key in files.values() for key in by_key}
    return JSONResponse(content={
        "filename": last.filename if last else None,
        "films": len(films),
        "missing": sorted(f.title for f in films if f.key not in have),
        "checking": is_refreshing(),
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
