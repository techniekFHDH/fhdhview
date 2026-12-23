# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

from datetime import datetime

from sqlmodel import Field, SQLModel


class FilmPoster(SQLModel, table=True):
    """A poster lookup result per film, keyed by its normalized title.

    Kept across XML uploads, so posters are only fetched once per film.
    A row with ``file=None`` records a failed lookup, retried later.
    """

    key: str = Field(primary_key=True)
    title: str
    file: str | None = None
    source: str | None = None
    source_url: str | None = None
    checked_at: datetime
