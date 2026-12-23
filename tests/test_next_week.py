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


def test_uploaded_files_are_listed_and_deleted(
        client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "poster_dir", str(tmp_path))
    now = schedule.today()

    def post(path: str, name: str, days: int):
        data = week(now + timedelta(days=days))
        assert client.post(path, auth=AUTH, files={"file": (name, data)}).status_code == 200

    def files():
        return {f["filename"]: f for f in client.get("/admin/uploads", auth=AUTH).json()}

    def delete(name: str) -> int:
        return client.delete(f"/admin/uploads/{files()[name]['id']}", auth=AUTH).status_code

    assert client.get("/admin/uploads").status_code == 401
    post("/admin/upload", "old.xml", -7)
    post("/admin/upload", "now.xml", 0)
    post("/admin/upload", "now.xml", 0)                      # the same file is listed once
    post("/admin/next", "next.xml", 1)
    assert list(files()) == ["next.xml", "now.xml", "old.xml"]
    assert "contents" not in files()["now.xml"]
    assert [(f["live"], f["waiting"]) for f in files().values()] == [(False, True), (True, False), (False, False)]

    old = files()["old.xml"]["id"]
    assert client.get(f"/admin/uploads/{old}", auth=AUTH).content == week(now - timedelta(days=7))
    assert client.get(f"/admin/uploads/{old}").status_code == 401
    assert client.delete(f"/admin/uploads/{old}").status_code == 401
    assert delete("now.xml") == 409 and delete("next.xml") == 409
    assert delete("old.xml") == 200 and list(files()) == ["next.xml", "now.xml"]
    assert client.delete(f"/admin/uploads/{old}", auth=AUTH).status_code == 404

    monkeypatch.setattr(schedule, "today", lambda: now + timedelta(days=1))
    assert activate()
    assert [(f["live"], f["waiting"]) for f in files().values()] == [(True, False), (False, False)]
    assert delete("now.xml") == 200                          # last week's can go now

    monkeypatch.setattr(schedule, "today", lambda: now)
    post("/admin/next", "later.xml", 2)
    client.delete("/admin/next", auth=AUTH)
    assert not files()["later.xml"]["waiting"] and delete("later.xml") == 200
