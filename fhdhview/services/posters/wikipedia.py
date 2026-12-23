# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Film posters on the English Wikipedia, for films that are not on the website.

Only used when somebody clicks "Fetch picture" in the preview. Most posters
there are copyrighted by the film's distributor.
"""

import json
import re
import urllib.parse

from fhdhview.services.posters import http
from fhdhview.services.posters.keys import film_key, title_variants

API = "https://en.wikipedia.org/w/api.php"


def parse_search(data: str, title: str) -> list[str]:
    """Image URLs of the films with exactly this title, best match first."""
    wanted = {film_key(t) for t in title_variants(title)}
    pages = json.loads(data).get("query", {}).get("pages", [])
    out = []
    for page in sorted(pages, key=lambda p: p.get("index", 0)):
        # "Nosferatu (2024 film)" is called "Nosferatu"
        name = re.sub(r"\s*\([^)]*\)$", "", page["title"])
        is_film = re.search(r"\bfilm\b", page.get("description", ""), re.IGNORECASE)
        image = page.get("original", {}).get("source")
        if image and is_film and film_key(name) in wanted:
            out.append(image.split("?")[0])
    return out


def find_images(title: str) -> list[str]:
    """Blocking: every variant of the title, until one gives a result."""
    for variant in reversed(title_variants(title)):      # without a series label first
        query = urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2,
            "generator": "search", "gsrsearch": f"{variant} film", "gsrlimit": 10,
            "prop": "pageimages|description", "piprop": "original", "pilicense": "any",
        })
        images = parse_search(http.get_text(f"{API}?{query}"), variant)
        if images:
            return images
    return []
