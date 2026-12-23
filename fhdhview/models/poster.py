# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from sqlmodel import Field, SQLModel


class FilmImage(SQLModel):
    """An image lookup result per film, keyed by its normalized title.

    Kept across XML uploads, so images are only fetched once per film.
    A row with ``file=None`` records a failed lookup, retried later.
    """

    key: str = Field(primary_key=True)
    title: str
    file: str | None = None
    source: str | None = None
    source_url: str | None = None
    checked_at: datetime


class FilmPoster(FilmImage, table=True):
    """Portrait poster (70x100)."""


class FilmStill(FilmImage, table=True):
    """Landscape film still, for the wide layout."""


class FilmCrop(SQLModel, table=True):
    """Which part of a film's picture the wide layout shows (see services.posters.crop)."""

    key: str = Field(primary_key=True)
    position: int          # 0 = top, 100 = bottom
    image: str             # fingerprint of the picture it was made for
