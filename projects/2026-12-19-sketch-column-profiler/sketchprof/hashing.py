"""Stable 64-bit hashing of column values.

Python's built-in ``hash`` is salted per process for strings, so sketches
built in different runs could not be merged. blake2b is in the standard
library, fast enough for profiling and stable across platforms and versions.
"""

from __future__ import annotations

import hashlib

MASK64 = (1 << 64) - 1


def hash64(value: str, seed: int = 0) -> int:
    """Return a stable unsigned 64-bit hash of ``value`` for a given seed."""
    digest = hashlib.blake2b(
        value.encode("utf-8"), digest_size=8, salt=seed.to_bytes(16, "little")
    ).digest()
    return int.from_bytes(digest, "little")


def index_pair(value: str, seed: int = 0) -> tuple[int, int]:
    """Two independent 32-bit hashes for double hashing (Kirsch-Mitzenmacher)."""
    h = hash64(value, seed)
    h1 = h & 0xFFFFFFFF
    h2 = (h >> 32) | 1  # odd, so successive rows never collapse onto one index
    return h1, h2
