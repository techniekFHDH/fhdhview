# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import os
import time
from pathlib import Path

from fastapi.testclient import TestClient

from fhdhview.core.config import settings

AUTH = ("username", settings.api_password or "")


def test_update_button(client: TestClient, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(settings, "update_dir", str(tmp_path))

    def status():
        return client.get("/admin/update", auth=AUTH).json()

    assert client.post("/admin/update").status_code == 401
    assert client.get("/admin/update").status_code == 401
    assert not status()["available"]                       # the script never ran here
    assert client.post("/admin/update", auth=AUTH).status_code == 409
    assert not (tmp_path / "request").exists()

    (tmp_path / "seen").touch()
    assert status()["available"]
    assert client.post("/admin/update", auth=AUTH).json()["state"] == "busy"
    assert (tmp_path / "request").exists()

    (tmp_path / "request").unlink()
    (tmp_path / "status").write_text("done\nabc1234, 23-12-2026\nUpdated.\n")
    assert status() == {"available": True, "state": "done", "version": "abc1234, 23-12-2026", "message": "Updated."}

    (tmp_path / "status").write_text("busy\nabc1234\nInstalling\n")
    old = time.time() - 3600
    os.utime(tmp_path / "status", (old, old))
    assert status()["state"] == "failed"                   # interrupted: the button works again
    os.utime(tmp_path / "seen", (old, old))
    assert not status()["available"]
