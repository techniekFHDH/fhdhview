# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from sqlmodel import SQLModel

from fhdhview.models.enums import KijkWijzer, Screen


class ScreeningRead(SQLModel):
    screen: Screen
    start: datetime
    end: datetime
    duration: int
    title: str
    rating: int
    seats_total: int
    seats_sold: int
    en_subs: bool = False
    intro: bool = False
    outro: bool = False
    kijkwijzer: list[KijkWijzer] = []
    tags: list[str] = []
    poster: str | None = None
    still: str | None = None
    crop: int | None = None      # 0 = top of the picture, 100 = bottom


class ScreeningPreview(ScreeningRead):
    """A screening in the preview, which also shows the removed ones."""

    session: int
    removed: bool = False
