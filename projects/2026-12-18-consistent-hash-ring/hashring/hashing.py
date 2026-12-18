"""Stable 64-bit hashing.

Python's built-in ``hash()`` is salted per process for strings, so it cannot
be used for placement that must agree across machines and restarts. Every
strategy here hashes through these helpers instead.
"""

from __future__ import annotations

import hashlib

MASK64 = (1 << 64) - 1


def hash64(*parts: str | int) -> int:
    """Return a stable unsigned 64-bit hash of the given parts.

    Parts are joined with a separator that cannot appear in their ``str``
    form ambiguously ("a", "bc" and "ab", "c" hash differently).
    """
    payload = "\x1f".join(f"{len(str(p))}:{p}" for p in parts).encode("utf-8")
    digest = hashlib.blake2b(payload, digest_size=8).digest()
    return int.from_bytes(digest, "big")


def unit_interval(value: int) -> float:
    """Map a 64-bit hash to a float strictly inside (0, 1).

    Uses the top 52 bits: with 53, the largest value plus 0.5 rounds to
    exactly 1.0, and rendezvous scoring would then divide by ln(1) = 0.
    """
    return (((value & MASK64) >> 12) + 0.5) / float(1 << 52)
