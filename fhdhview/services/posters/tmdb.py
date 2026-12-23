# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Optional fallback: The Movie Database (TMDB).

Only used when ``TMDB_API_KEY`` is set. TMDB's free licence is for
non-commercial use; check with TMDB before enabling this in production.
Only exact title matches are accepted, to avoid showing the wrong film.
"""

import json
import urllib.parse

from fhdhview.services.posters import http
from fhdhview.services.posters.keys import film_key, keys_match

SEARCH_URL = "https://api.themoviedb.org/3/search/movie"
IMAGE_URL = "https://image.tmdb.org/t/p/w780"


def find_poster_url(api_key: str, title: str) -> str | None:
    params = {"query": title, "language": "nl-NL", "include_adult": "false"}
    headers: dict[str, str] = {}
    if len(api_key) > 40:  # v4 read access token
        headers["Authorization"] = f"Bearer {api_key}"
    else:
        params["api_key"] = api_key
    data = json.loads(http.get_text(f"{SEARCH_URL}?{urllib.parse.urlencode(params)}", headers))
    key = film_key(title)
    for result in data.get("results", [])[:10]:
        names = {result.get("title") or "", result.get("original_title") or ""}
        if result.get("poster_path") and any(keys_match(key, film_key(n)) for n in names if n):
            return IMAGE_URL + str(result["poster_path"])
    return None
