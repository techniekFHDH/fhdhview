# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Turn a downloaded poster into a small local JPEG for the display."""

import io
from pathlib import Path

from PIL import Image, ImageOps


def save_poster(data: bytes, target: Path, height: int, landscape: bool = False) -> None:
    """Scale to ``height`` px (never up), flatten to RGB and write a progressive JPEG.

    ``landscape`` refuses images that are not wider than tall (for stills).
    """
    with Image.open(io.BytesIO(data)) as source:
        if landscape and source.width <= source.height:
            raise ValueError(f"not a landscape image ({source.width}x{source.height})")
        # decode big JPEGs at a reduced scale: a 100-megapixel original then
        # needs a few MB of memory instead of ~300 MB
        source.draft("RGB", (height, height))
        img: Image.Image = ImageOps.exif_transpose(source)
        if img.mode != "RGB":
            background = Image.new("RGB", img.size, (255, 255, 255))
            rgba = img.convert("RGBA")
            background.paste(rgba, mask=rgba.getchannel("A"))
            img = background
        if img.height > height:
            width = round(img.width * height / img.height)
            img = img.resize((width, height), Image.Resampling.LANCZOS)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(".tmp")
        img.save(tmp, "JPEG", quality=84, progressive=True, optimize=True)
        tmp.replace(target)
