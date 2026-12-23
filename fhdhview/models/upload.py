# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import date, datetime

from sqlmodel import Field, SQLModel


class LastUpload(SQLModel, table=True):
    """The ScreenWriter XML now on the display (one row), to put in a bundle."""

    id: int = Field(default=1, primary_key=True)
    filename: str
    xml: bytes
    uploaded_at: datetime


class NextUpload(SQLModel, table=True):
    """The file for next week (one row), which goes on the display on its first day."""

    id: int = Field(default=1, primary_key=True)
    filename: str
    contents: bytes
    first_day: date
    last_day: date
    films: int


class StoredUpload(SQLModel, table=True):
    """Every uploaded file, listed on /admin until somebody deletes it."""

    id: str = Field(primary_key=True)     # hash of the contents, so the same file is listed once
    filename: str
    contents: bytes
    size: int
    uploaded_at: datetime
    first_day: date | None
    last_day: date | None
    films: int
    live: bool = False                    # on the display now
    waiting: bool = False                 # waiting for next week
