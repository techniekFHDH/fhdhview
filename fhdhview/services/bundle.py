# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""One file with a tested schedule: the ScreenWriter XML plus its images.

Made on the PC where the schedule was checked, uploaded to the live server::

    schedule.xml
    posters/<film-key>.jpg
    stills/<film-key>.jpg
    crops.json              which part of each picture the wide layout shows

A bundle is checked completely before anything on the server changes.
"""

import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

XML_NAME = "schedule.xml"
CROPS_NAME = "crops.json"
FOLDERS = {"poster": "posters", "still": "stills"}
MAX_XML_BYTES = 10 * 1024 * 1024
MAX_BUNDLE_BYTES = 100 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_IMAGE_SIDE = 5000
MAX_ENTRIES = 2000
_IMAGE_NAME = re.compile(r"(posters|stills)/([a-z0-9-]+)\.jpg")


class BundleError(ValueError):
    """The uploaded file is not a usable bundle."""


@dataclass
class Bundle:
    xml: bytes
    images: dict[str, dict[str, bytes]] = field(default_factory=dict)  # kind -> film key -> JPEG
    crops: dict[str, int] = field(default_factory=dict)                # film key -> 0..100


def write_bundle(xml: bytes, files: dict[str, dict[str, Path]], crops: dict[str, int]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(XML_NAME, xml)
        z.writestr(CROPS_NAME, json.dumps(crops))
        for kind, by_key in files.items():
            for key, path in by_key.items():
                z.write(path, f"{FOLDERS[kind]}/{key}.jpg", zipfile.ZIP_STORED)
    return buf.getvalue()


def _check_jpeg(name: str, data: bytes) -> None:
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as img:
            if max(img.size) > MAX_IMAGE_SIDE:
                raise BundleError(f"Image too large in bundle: {name}")
            img.load()
    except BundleError:
        raise
    except Exception as e:
        raise BundleError(f"Damaged image in bundle: {name}") from e


def _read_crops(data: bytes) -> dict[str, int]:
    crops = json.loads(data)
    if not isinstance(crops, dict) or not all(
            type(p) is int and 0 <= p <= 100 for p in crops.values()):
        raise BundleError(f"Damaged {CROPS_NAME} in bundle")
    return crops


def read_bundle(data: bytes) -> Bundle:
    """Blocking: read and check a bundle; raises BundleError."""
    kinds = {folder: kind for kind, folder in FOLDERS.items()}
    bundle = Bundle(xml=b"", images={kind: {} for kind in FOLDERS})
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            entries = [i for i in z.infolist() if not i.is_dir()]
            if len(entries) > MAX_ENTRIES or sum(i.file_size for i in entries) > 2 * MAX_BUNDLE_BYTES:
                raise BundleError("Bundle too large")
            for info in entries:
                match = _IMAGE_NAME.fullmatch(info.filename)
                if info.filename == XML_NAME:
                    if info.file_size > MAX_XML_BYTES:
                        raise BundleError("Schedule in bundle too large")
                    bundle.xml = z.read(info)
                elif info.filename == CROPS_NAME:
                    if info.file_size > MAX_IMAGE_BYTES:
                        raise BundleError(f"{CROPS_NAME} in bundle too large")
                    bundle.crops = _read_crops(z.read(info))
                elif match:
                    if info.file_size > MAX_IMAGE_BYTES:
                        raise BundleError(f"Image too large in bundle: {info.filename}")
                    content = z.read(info)
                    _check_jpeg(info.filename, content)
                    bundle.images[kinds[match[1]]][match[2]] = content
                else:
                    raise BundleError(f"Unexpected file in bundle: {info.filename}")
    except BundleError:
        raise
    except Exception as e:  # truncated, encrypted, not a zip at all
        raise BundleError("Not a valid bundle file") from e
    if not bundle.xml:
        raise BundleError(f"Bundle has no {XML_NAME}")
    return bundle
