# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from sqlmodel import Field, SQLModel


class LastUpload(SQLModel, table=True):
    """The ScreenWriter XML now on the display (one row), to put in a bundle."""

    id: int = Field(default=1, primary_key=True)
    filename: str
    xml: bytes
    uploaded_at: datetime
