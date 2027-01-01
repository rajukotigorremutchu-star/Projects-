"""Load a paired-prediction CSV: one row per test example, a 0/1 label and
the scores of two models for that same example."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass


class DataError(ValueError):
    """Bad input file; the message names the file and, when known, the line."""


@dataclass(frozen=True)
class Paired:
    labels: list[int]
    scores_a: list[float]
    scores_b: list[float]
    name_a: str
    name_b: str

    def __len__(self) -> int:
        return len(self.labels)

    @property
    def positives(self) -> int:
        return sum(self.labels)


def _parse_label(raw: str, where: str) -> int:
    value = raw.strip().lower()
    if value in ("1", "true", "yes"):
        return 1
    if value in ("0", "false", "no"):
        return 0
    raise DataError(f"{where}: label must be 0/1, got {raw!r}")


def _parse_score(raw: str, column: str, where: str) -> float:
    try:
        value = float(raw)
    except ValueError:
        raise DataError(f"{where}: {column} is not a number: {raw!r}") from None
    if not math.isfinite(value):
        raise DataError(f"{where}: {column} must be finite, got {raw!r}")
    return value


def load_paired(path: str, label: str, a: str, b: str) -> Paired:
    """Read ``path`` and return the label and the two score columns.

    Every row must have all three values; a missing score is an error
    rather than a dropped row, because dropping rows for one model only
    would break the pairing that every test here relies on.
    """
    try:
        handle = open(path, newline="", encoding="utf-8")
    except OSError as exc:
        raise DataError(f"{path}: cannot open ({exc.strerror})") from None
    with handle:
        reader = csv.DictReader(handle)
        header = reader.fieldnames or []
        missing = [c for c in (label, a, b) if c not in header]
        if missing:
            raise DataError(f"{path}: missing column(s) {', '.join(missing)}; header is {header}")
        if a == b:
            raise DataError(f"{path}: the two score columns must differ")
        labels: list[int] = []
        scores_a: list[float] = []
        scores_b: list[float] = []
        for row in reader:
            where = f"{path}:{reader.line_num}"
            labels.append(_parse_label(row[label] or "", where))
            scores_a.append(_parse_score(row[a] or "", a, where))
            scores_b.append(_parse_score(row[b] or "", b, where))
    if not labels:
        raise DataError(f"{path}: no data rows")
    pos = sum(labels)
    if pos == 0 or pos == len(labels):
        raise DataError(f"{path}: need both classes in {label!r}; found only {labels[0]}")
    return Paired(labels, scores_a, scores_b, a, b)
