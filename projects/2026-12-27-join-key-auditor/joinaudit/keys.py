"""Read a CSV side of a join and extract its (possibly composite) join keys.

A key is a tuple of strings, one per key column. Following SQL equality
semantics, a row whose key has *any* null part never matches anything; such
rows are counted separately instead of being grouped under a null key.
"""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable, Sequence

DEFAULT_NULLS = frozenset({"", "null", "NULL", "None", "NaN", "nan", "\\N"})

Key = tuple


class MissingKeyColumn(ValueError):
    """Raised when a key column is missing from the input."""


@dataclass
class KeyColumn:
    """Counts of keys found on one side of the join."""

    name: str
    columns: tuple
    rows: int = 0
    null_key_rows: int = 0
    counts: Counter = field(default_factory=Counter)

    @property
    def keyed_rows(self) -> int:
        return self.rows - self.null_key_rows

    @property
    def distinct(self) -> int:
        return len(self.counts)

    @property
    def duplicate_keys(self) -> int:
        """Number of distinct keys that occur more than once."""
        return sum(1 for c in self.counts.values() if c > 1)

    @property
    def max_multiplicity(self) -> int:
        return max(self.counts.values(), default=0)

    @property
    def is_unique(self) -> bool:
        return self.max_multiplicity <= 1


def _key_of(row: dict, columns: Sequence[str], nulls: frozenset) -> Key | None:
    parts = []
    for col in columns:
        value = row.get(col)
        if value is None or value in nulls:
            return None
        parts.append(value)
    return tuple(parts)


def collect_keys(
    rows: Iterable[dict],
    columns: Sequence[str],
    name: str = "side",
    nulls: frozenset = DEFAULT_NULLS,
) -> KeyColumn:
    """Count raw (un-normalized) keys in an iterable of dict rows."""
    side = KeyColumn(name=name, columns=tuple(columns))
    for row in rows:
        side.rows += 1
        key = _key_of(row, columns, nulls)
        if key is None:
            side.null_key_rows += 1
        else:
            side.counts[key] += 1
    return side


def read_csv_keys(
    path: str,
    columns: Sequence[str],
    name: str | None = None,
    nulls: frozenset = DEFAULT_NULLS,
) -> KeyColumn:
    """Read one CSV file and count its join keys. Fails if a key column is absent."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [c for c in columns if c not in header]
        if missing:
            raise MissingKeyColumn(
                f"{path}: key column(s) {', '.join(missing)} not in header "
                f"({', '.join(header) or 'empty file'})"
            )
        return collect_keys(reader, columns, name=name or path, nulls=nulls)
