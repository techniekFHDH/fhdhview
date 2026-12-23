# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Normalized film keys, used to match ScreenWriter titles to website films."""

import re
import unicodedata

from fhdhview.services.screenwriter.importer import _clean_title

# Words that may follow a film's name in a title or slug without making it
# a different film: "Fjord - EN subs", "persona-digitale-restauratie", ...
NOISE_WORDS = frozenset({
    "en", "nl", "subs", "sub", "met", "inleiding", "nagesprek", "voorfilms",
    "re", "release", "4k", "restoration", "restored", "digitale", "restauratie",
    "anniversary", "edition", "epic", "summer", "preview", "premiere",
    "voorpremiere", "sneak", "special", "and", "voorgesprek",
})
# a series label in front of the film's name: "EDUCATIE: ...", "STUDIO F presents: ..."
_SERIES_PREFIX = re.compile(r"^(?:[A-Z0-9][A-Z0-9 &'.-]{2,}|[^:]*\bpresents?)\s*:\s+(?=\S)")
_ORDINAL = re.compile(r"^\d+(st|nd|rd|th|e|ste)$")


def film_key(title: str) -> str:
    """'L'Étranger - EN subs' -> 'letranger' (the same shape as website slugs)."""
    text = unicodedata.normalize("NFKD", _clean_title(title))
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"['’`´]", "", text)
    text = text.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:120]


def _is_noise(tokens: list[str]) -> bool:
    return bool(tokens) and all(t in NOISE_WORDS or _ORDINAL.match(t) for t in tokens)


def keys_match(a: str, b: str) -> bool:
    """True when two keys name the same film, allowing only noise words as a difference."""
    if not a or not b:
        return False
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    if long.startswith(short + "-"):
        return _is_noise(long[len(short) + 1:].split("-"))
    return False


def title_variants(title: str) -> list[str]:
    """The title, then without a series label: for searches outside the website.

    'How to Train Your Dragon - Medieval Revival' -> also 'How to Train Your Dragon';
    'STUDIO F presents: The Muppet Christmas Carol' -> also 'The Muppet Christmas Carol'.
    """
    out = [_clean_title(title)]
    if " - " in out[0]:
        out.append(out[0].split(" - ")[0].strip())
    for t in list(out):
        m = _SERIES_PREFIX.match(t)
        if m:
            out.append(t[m.end():].strip())
    return list(dict.fromkeys(t for t in out if t))
