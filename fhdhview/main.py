# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import contextlib
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from fhdhview.api.admin import router as admin_router
from fhdhview.api.health import router as health_router
from fhdhview.api.info import router as info_router
from fhdhview.api.screenings import router as screenings_router
from fhdhview.core.config import settings
from fhdhview.core.database import init_db
from fhdhview.services.posters.resolver import ensure_dirs, poster_dir, refresh_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Runs on startup: ensure DB tables exist, keep posters up to date"""
    await init_db()
    task = asyncio.create_task(refresh_loop()) if settings.posters_enabled else None
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Filmhuis Den Haag Signage", lifespan=lifespan)

BASE_DIR = Path(__file__).resolve().parent

app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
ensure_dirs()
app.mount("/posters", StaticFiles(directory=poster_dir()), name="posters")

app.include_router(admin_router)
app.include_router(health_router)
app.include_router(info_router)
app.include_router(screenings_router, prefix="/api")
