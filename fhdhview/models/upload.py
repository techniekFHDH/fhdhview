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
