# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import asyncio
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fhdhview.core.config import settings
from fhdhview.services import schedule
from fhdhview.services.bundle import write_bundle
from tests.conftest import test_session_maker

AUTH = ("username", settings.api_password or "")
XML = Path("tests/data/minimal.xml").read_bytes()


def week(start: date) -> bytes:
    """The test schedule, moved to one day."""
    day = f"{start:%Y%m%d}".encode()
    return re.sub(rb"(<(?:start|end)>)\d{8}", lambda m: m[1] + day, XML)


def activate() -> bool:
    async def run() -> bool:
        async with test_session_maker() as session:
            return await schedule.activate_next(session)

    return asyncio.run(run())


def test_next_week_waits_for_its_first_day(
        client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "poster_dir", str(tmp_path))
    now = schedule.today()
    tomorrow = now + timedelta(days=1)

    def post(path: str, name: str, data: bytes):
        return client.post(path, auth=AUTH, files={"file": (name, data)})

    def status():
        return client.get("/admin/status", auth=AUTH).json()

    assert client.post("/admin/next", files={"file": ("a.xml", XML)}).status_code == 401
    assert client.delete("/admin/next").status_code == 401
    assert post("/admin/upload", "this.xml", week(now)).status_code == 200
    assert status()["next"] is None and status()["first_day"] == now.isoformat()

    # wrong files leave everything as it was
    assert post("/admin/next", "this.xml", week(now)).status_code == 422
    assert post("/admin/next", "bad.zip", b"nope").status_code == 422
    assert post("/admin/upload?ask=true", "next.xml", week(tomorrow)).status_code == 409
    assert status()["filename"] == "this.xml" and status()["next"] is None

    bundle = write_bundle(week(tomorrow), {}, {})
    assert post("/admin/next", "next.zip", bundle).json()["first_day"] == tomorrow.isoformat()
    assert not activate()                                    # still today
    assert status()["filename"] == "this.xml"
    assert status()["next"]["filename"] == "next.zip"

    assert client.delete("/admin/next", auth=AUTH).status_code == 200
    assert status()["next"] is None
    post("/admin/next", "next.zip", bundle)

    monkeypatch.setattr(schedule, "today", lambda: tomorrow)  # midnight
    assert activate()
    assert status()["filename"] == "next.zip" and status()["next"] is None
    assert status()["first_day"] == tomorrow.isoformat()
    assert not activate()
