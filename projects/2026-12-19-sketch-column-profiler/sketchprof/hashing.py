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


def row_hashes(value: str, rows: int, seed: int = 0) -> list[int]:
    """``rows`` independent 32-bit hashes from one blake2b digest (rows <= 16).

    Double hashing (h1 + i * h2) looks cheaper but makes two values collide in
    every row with probability 1/width**2 instead of 1/width**rows, which
    showed up as a heavy hitter's count leaking onto a rare value in tests.
    """
    if not 1 <= rows <= 16:
        raise ValueError("rows must be between 1 and 16")
    digest = hashlib.blake2b(
        value.encode("utf-8"), digest_size=4 * rows, salt=seed.to_bytes(16, "little")
    ).digest()
    return [int.from_bytes(digest[4 * i: 4 * i + 4], "little") for i in range(rows)]
