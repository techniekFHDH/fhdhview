# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Ask the server for the newest version, through files shared with docker/update.sh."""

import time
from pathlib import Path

from fhdhview.core.config import settings

SEEN_SECONDS = 180          # the script runs every few seconds
BUSY_SECONDS = 30 * 60      # an update that takes longer was interrupted


def _age(path: Path) -> float | None:
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return None


def update_status() -> dict[str, str | bool]:
    folder = Path(settings.update_dir)
    try:
        lines = (folder / "status").read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    state, version, message = (lines + ["", "", ""])[:3]
    age = _age(folder / "status")
    if state == "busy" and (age is None or age > BUSY_SECONDS):
        state, message = "failed", "The last update was interrupted."
    if (folder / "request").exists():
        state, message = "busy", "Waiting for the server, a few seconds"
    seen = _age(folder / "seen")
    available = state == "busy" or (seen is not None and seen < SEEN_SECONDS)
    return {"available": available, "state": state, "version": version, "message": message}


def request_update() -> bool:
    """False when the update script is not running on this machine."""
    status = update_status()
    if not status["available"]:
        return False
    if status["state"] != "busy":
        (Path(settings.update_dir) / "request").touch()
    return True
