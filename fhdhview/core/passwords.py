# SPDX-FileCopyrightText: 2026 Filmhuis Den Haag
# SPDX-License-Identifier: AGPL-3.0-or-later

"""Check the admin password against a salted scrypt hash.

The hash can be in the code: it is made to be slow to guess from, unlike the
password itself. Make a new one with ``python -m scripts.hash_password``.
"""

import base64
import hashlib
import hmac
import secrets
import threading

N, R, P = 2**16, 8, 1   # about 64 MB of memory and a fraction of a second per try

_lock = threading.Lock()                 # one try at a time: bounds memory, slows guessing
_run_key = secrets.token_bytes(32)
_accepted: tuple[str, bytes] | None = None   # (hash, keyed digest) of the last correct password


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r, dklen=32)


def hash_password(password: str, n: int = N) -> str:
    salt = secrets.token_bytes(16)
    digest = _scrypt(password, salt, n, R, P)
    return ":".join(["scrypt", str(n), str(R), str(P),
                     base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


def verify_password(password: str, stored: str) -> bool:
    """A correct password is remembered while the server runs, so only the first
    request pays for the slow check."""
    global _accepted
    quick = hmac.digest(_run_key, password.encode(), "sha256")
    seen = _accepted
    if seen and seen[0] == stored and hmac.compare_digest(seen[1], quick):
        return True
    scheme, n, r, p, salt, digest = stored.split(":")
    if scheme != "scrypt":
        raise ValueError("Unknown password hash")
    with _lock:
        actual = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    if not hmac.compare_digest(actual, base64.b64decode(digest)):
        return False
    _accepted = (stored, quick)
    return True
