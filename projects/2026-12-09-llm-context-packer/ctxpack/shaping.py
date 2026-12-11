"""Text shaping helpers: truncation to a token limit and near-duplicate detection."""

from __future__ import annotations

import re

from .tokens import TokenCounter

TRUNCATION_MARKER = " [truncated]"

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
_WORD = re.compile(r"\w+", re.UNICODE)


def truncate_to_tokens(
    text: str,
    max_tokens: int,
    counter: TokenCounter,
    marker: str = TRUNCATION_MARKER,
) -> str:
    """Return the longest prefix of ``text`` (plus ``marker``) within ``max_tokens``.

    Cuts at a sentence boundary when at least one whole sentence fits, otherwise at a
    word boundary. Returns ``text`` unchanged if it already fits, and ``""`` if not
    even one word fits.
    """
    if counter(text) <= max_tokens:
        return text
    sentences = _SENTENCE_END.split(text.strip())
    kept: list[str] = []
    for sentence in sentences:
        candidate = " ".join(kept + [sentence])
        if counter(candidate + marker) > max_tokens:
            break
        kept.append(sentence)
    if kept:
        return " ".join(kept) + marker
    words = text.split()
    lo, hi = 0, len(words)
    while lo < hi:  # largest n with words[:n] + marker fitting
        mid = (lo + hi + 1) // 2
        if counter(" ".join(words[:mid]) + marker) <= max_tokens:
            lo = mid
        else:
            hi = mid - 1
    return " ".join(words[:lo]) + marker if lo else ""


def shingles(text: str, size: int = 3) -> frozenset[tuple[str, ...]]:
    """Lower-cased word ``size``-grams; short texts yield one shingle of all words."""
    words = [w.lower() for w in _WORD.findall(text)]
    if len(words) < size:
        return frozenset([tuple(words)]) if words else frozenset()
    return frozenset(tuple(words[i : i + size]) for i in range(len(words) - size + 1))


def jaccard(a: frozenset, b: frozenset) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)
