# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Small blocking HTTP helpers; call them through asyncio.to_thread."""

import urllib.error
import urllib.request

USER_AGENT = "fhdhview-posters/1.0 (+https://github.com/Filmhuis-Den-Haag/fhdhview)"
TIMEOUT = 20
MAX_BYTES = 25 * 1024 * 1024


class NotFound(Exception):
    pass


def get_bytes(url: str, headers: dict[str, str] | None = None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            data: bytes = r.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise NotFound(url) from e
        raise
    if len(data) > MAX_BYTES:
        raise ValueError(f"Response too large: {url}")
    return data


def get_text(url: str, headers: dict[str, str] | None = None) -> str:
    return get_bytes(url, headers).decode("utf-8", errors="replace")
