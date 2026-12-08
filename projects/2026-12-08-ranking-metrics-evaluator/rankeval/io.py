"""Readers for qrels (relevance judgments) and run (system output) files.

Both formats are whitespace-separated text, one record per line; blank lines and
lines starting with ``#`` are ignored.

qrels:  ``query_id  doc_id  relevance``      (relevance is an integer >= 0)
run:    ``query_id  doc_id  score``          (score is any float)

A run is turned into a ranked list per query by sorting on score descending and
breaking ties by ``doc_id`` ascending, so the same file always yields the same
ranking regardless of line order.
"""

from __future__ import annotations

from pathlib import Path

Qrels = dict[str, dict[str, int]]
Run = dict[str, list[str]]


class FormatError(ValueError):
    """Raised for a malformed line, with the file name and line number."""


def _records(path: str | Path):
    with open(path, encoding="utf-8") as handle:
        for lineno, raw in enumerate(handle, start=1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) != 3:
                raise FormatError(f"{path}:{lineno}: expected 3 fields, got {len(parts)}")
            yield lineno, parts


def parse_qrels(path) -> Qrels:
    """Load judgments. Later duplicates of a (query, doc) pair are an error."""
    qrels: Qrels = {}
    for lineno, (qid, doc, rel) in _records(path):
        try:
            grade = int(rel)
        except ValueError:
            raise FormatError(f"{path}:{lineno}: relevance {rel!r} is not an integer") from None
        if grade < 0:
            raise FormatError(f"{path}:{lineno}: relevance must be >= 0, got {grade}")
        docs = qrels.setdefault(qid, {})
        if doc in docs:
            raise FormatError(f"{path}:{lineno}: duplicate judgment for {qid}/{doc}")
        docs[doc] = grade
    return qrels


def parse_run(path) -> Run:
    """Load a run and return a deterministic ranked list of doc ids per query.

    If a document appears twice for one query, the higher score is kept (systems
    that merge candidate lists sometimes emit duplicates; counting a doc twice would
    inflate precision).
    """
    scores: dict[str, dict[str, float]] = {}
    for lineno, (qid, doc, score) in _records(path):
        try:
            value = float(score)
        except ValueError:
            raise FormatError(f"{path}:{lineno}: score {score!r} is not a number") from None
        if value != value:  # NaN would make the sort order undefined
            raise FormatError(f"{path}:{lineno}: score is NaN")
        docs = scores.setdefault(qid, {})
        docs[doc] = max(value, docs.get(doc, float("-inf")))
    return {qid: rank_documents(docs) for qid, docs in scores.items()}


def rank_documents(doc_scores: dict[str, float]) -> list[str]:
    """Sort by score descending, then doc id ascending for stable tie-breaking."""
    return [doc for doc, _ in sorted(doc_scores.items(), key=lambda item: (-item[1], item[0]))]
