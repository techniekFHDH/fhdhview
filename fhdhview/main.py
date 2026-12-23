# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from fhdhview.api.admin import router as admin_router
from fhdhview.api.health import router as health_router
from fhdhview.api.info import router as info_router
from fhdhview.api.screenings import router as screenings_router
from fhdhview.core.config import settings
from fhdhview.core.database import init_db
from fhdhview.services.posters.resolver import ensure_dirs, poster_dir, refresh_loop
from fhdhview.services.schedule import activation_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs on startup: ensure DB tables exist, keep posters and the schedule up to date"""
    await init_db()
    tasks = [asyncio.create_task(activation_loop())]
    if settings.posters_enabled:
        tasks.append(asyncio.create_task(refresh_loop()))
    yield
    for task in tasks:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Filmhuis Den Haag Signage", lifespan=lifespan)


@app.middleware("http")
async def revalidate_frontend(request: Request, call_next):
    """The display page and its CSS/JS: the browser must check for a new version
    (a cheap 304 when nothing changed), so a deploy reaches the screen on its next
    reload instead of whenever a heuristic cache expires."""
    response = await call_next(request)
    if request.url.path.startswith(("/static/", "/info")):
        response.headers["Cache-Control"] = "no-cache"
    return response

BASE_DIR = Path(__file__).resolve().parent

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
ensure_dirs()
app.mount("/posters", StaticFiles(directory=poster_dir()), name="posters")

app.include_router(admin_router)
app.include_router(health_router)
app.include_router(info_router)
app.include_router(screenings_router, prefix="/api")
