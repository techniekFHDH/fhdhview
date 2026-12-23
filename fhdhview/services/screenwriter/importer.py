# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

import re

from sqlmodel import delete
from sqlmodel.ext.asyncio.session import AsyncSession

from fhdhview.models.enums import Screen
from fhdhview.models.screening import KijkWijzer, Screening
from fhdhview.models.tags import kijkwijzer, screens
from fhdhview.services.screenwriter.schema import AAMPos

# Delimiters used to attach notes to titles
DASH_DELIMITERS = (" - ", " – ", " — ", "- ")

# Explicit list of known screening notes (exact matches only)
KNOWN_SCREENING_NOTES = frozenset({
    # Subtitles
    "en subs",
    "en sub",
    "nl subs",
    "nl sub",

    # Events & talks
    "met inleiding",
    "met nagesprek",
    "met inleiding en nagesprek",
    "met voorfilms en nagesprek",

    # Combined notes
    "en subs met inleiding",
    "en subs en nagesprek",
})


def clean_title(title: str) -> str:
    """Peel off trailing presentation notes using an explicit blacklist."""
    for dash in DASH_DELIMITERS:
        while dash in title:
            prefix, _, suffix = title.rpartition(dash)
            # Exact string check (case-insensitive and trimmed)
            if suffix.strip().lower() in KNOWN_SCREENING_NOTES:
                title = prefix.strip()
            else:
                break

    return title.strip()


# Labels in front of a film's name that the display leaves out. Only known ones:
# in "Dune: Part Three" the part before the colon belongs to the title.
_DISPLAY_LABEL = re.compile(
    r"^(?:educatie\s*:|[^:]*\bpresent(?:s|eert)\s*:|cinekid\s+presenteert\b)\s*(?=\S)", re.IGNORECASE)


def display_title(title: str) -> str:
    """The film's name for the display: 'EDUCATIE: Midnight In Paris' -> 'Midnight In Paris'.

    The database keeps the full title, which images are matched and stored by.
    """
    return _DISPLAY_LABEL.sub("", title, count=1)


async def import_sessions(data: AAMPos, session: AsyncSession):
    # purge old rows
    await session.exec(delete(Screening))

    # add new screenings from data
    for screening in data.sessions.root:

        kijk: list[KijkWijzer] = []
        for k in kijkwijzer:
            if k in screening.attributes:
                kijk.append(kijkwijzer[k])
                screening.attributes.remove(k)

        if "EN subs" in screening.attributes:
            en_subs = True
            screening.attributes.remove("EN subs")
        else:
            en_subs = False

        if "with introduction" in screening.attributes:
            intro = True
            screening.attributes.remove("with introduction")
        else:
            intro = False

        if "with after talk" in screening.attributes:
            outro = True
            screening.attributes.remove("with after talk")
        else:
            outro = False

        new_screening = Screening(
            session=screening.session_id,
            screen=screens.get(screening.screen_identifier, Screen.ONE),
            complex_ident=screening.complex_identifier,
            start=screening.start,
            end=screening.end,
            duration=screening.feature_duration,
            title=clean_title(screening.title),
            rating=screening.rating,
            seats_total=screening.seats_available,
            seats_sold=screening.seats_sold,
            en_subs=en_subs,
            intro=intro,
            outro=outro,
            kijkwijzer=kijk,
            tags=screening.attributes
        )

        session.add(new_screening)
    await session.commit()
