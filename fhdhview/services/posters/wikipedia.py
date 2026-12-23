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
WIKIDATA = "https://www.wikidata.org/w/api.php"
IMAGE = {"prop": "pageimages|description", "piprop": "original", "pilicense": "any"}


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


def _ask(api: str, **query: str) -> str:
    return http.get_text(f"{api}?{urllib.parse.urlencode({**query, 'format': 'json', 'formatversion': 2})}")


def _by_dutch_title(title: str) -> list[str]:
    """Wikidata knows many films by their Dutch title, and their English page."""
    found = json.loads(_ask(WIKIDATA, action="wbsearchentities", search=title, language="nl", uselang="en", limit="10"))
    ids = [r["id"] for r in found.get("search", [])
           if re.search(r"\bfilm\b", r.get("description", ""), re.IGNORECASE)
           and film_key(r.get("match", {}).get("text", "")) == film_key(title)]
    if not ids:
        return []
    entities = json.loads(_ask(WIKIDATA, action="wbgetentities", ids="|".join(ids),
                               props="sitelinks", sitefilter="enwiki")).get("entities", {})
    pages = [e["sitelinks"]["enwiki"]["title"] for e in entities.values() if e.get("sitelinks", {}).get("enwiki")]
    if not pages:
        return []
    data = json.loads(_ask(API, action="query", titles="|".join(pages), **IMAGE))
    images = [p.get("original", {}).get("source") for p in data.get("query", {}).get("pages", [])]
    return [i.split("?")[0] for i in images if i]


def find_images(title: str) -> list[str]:
    """Blocking: every variant of the title, until one gives a result."""
    for variant in reversed(title_variants(title)):      # without a series label first
        data = _ask(API, action="query", generator="search", gsrsearch=f"{variant} film", gsrlimit="10", **IMAGE)
        images = parse_search(data, variant) or _by_dutch_title(variant)
        if images:
            return images
    return []
