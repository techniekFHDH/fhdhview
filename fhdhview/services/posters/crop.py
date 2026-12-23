# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Which part of a picture the display's wide strip shows.

The strip is much wider than a film still, so only a band of the picture is
visible. Its position is a percentage, as in CSS object-position: 0 shows the
top, 100 the bottom. It is placed on the faces in the picture.

Face detection needs OpenCV (poetry install --with app), which only the PC that
prepares the schedule has; positions reach the live server in the bundle.
Model: YuNet by Shiqi Yu, MIT License, from github.com/opencv/opencv_zoo.
"""

import hashlib
import importlib
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

STRIP_RATIO = 368 / 86                    # width / height of the strip at 1080p
DEFAULTS = {"still": 45, "poster": 28}    # without faces; the same as in style.css
MODEL = Path(__file__).with_name("face_detection_yunet_2023mar.onnx")


@lru_cache(maxsize=1)
def _cv2() -> Any:
    os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
    try:
        return importlib.import_module("cv2")
    except ImportError:
        return None


def available() -> bool:
    return _cv2() is not None


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:32]


def best_position(faces: list[tuple[float, float, float, float, float]], width: int, height: int) -> int | None:
    """The position that shows the faces (x, y, w, h, score) best; None without faces."""
    band = width / STRIP_RATIO
    free = height - band
    if not faces or free <= 0:
        return None
    # some room above the face, for the hair
    boxes = [(x, y - .15 * h, w, h * 1.2, score) for x, y, w, h, score in faces]
    area = sum(w * h for _, _, w, h, _ in boxes)
    centre = sum((y + h / 2) * w * h for _, y, w, h, _ in boxes) / area

    def value(position: int) -> float:
        top = free * position / 100
        total = 0.0
        for x, y, w, h, score in boxes:
            visible = max(0.0, min(top + band, y + h) - max(top, y)) / min(h, band)
            faded = x + w / 2 < width * .2          # the left of the strip fades out
            total += score * (w * h) ** .5 * visible ** 2 * (.4 if faded else 1)
        return total - abs(top + band * .45 - centre) * .05

    return max(range(0, 101, 5), key=value)


def auto_position(path: Path, kind: str) -> int | None:
    """Blocking: the best position for a cached image; None when OpenCV is missing."""
    cv2 = _cv2()
    if cv2 is None:
        return None
    try:
        image = cv2.imdecode(importlib.import_module("numpy").fromfile(str(path), dtype="uint8"), 1)
        height, width = image.shape[:2]
        _, found = cv2.FaceDetectorYN.create(str(MODEL), "", (width, height), .6).detect(image)
        faces = [] if found is None else [
            (float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[-1])) for f in found]
        position = best_position(faces, width, height)
    except Exception as e:  # noqa: BLE001
        log.warning("Crop: no face detection for %s: %s", path.name, e)
        position = None
    return DEFAULTS[kind] if position is None else position


def next_position(current: int | None, auto: int) -> int:
    """Another crop: the automatic one, then the others from top to bottom, and around."""
    options = [auto] + [p for p in range(0, 101, 20) if abs(p - auto) >= 10]
    return options[(options.index(current) + 1) % len(options)] if current in options else auto
