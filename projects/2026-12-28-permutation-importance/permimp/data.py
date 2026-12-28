"""Load a numeric feature table with a 0/1 label column from CSV.

Every non-label column (minus any listed in ``drop``) must parse as a float
on every row; errors name the file and line so a bad export is easy to fix.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass


class DataError(ValueError):
    """Raised for malformed input files."""


@dataclass
class Dataset:
    features: list[str]
    X: list[list[float]]
    y: list[int]

    def __len__(self) -> int:
        return len(self.y)

    def column(self, name: str) -> list[float]:
        j = self.features.index(name)
        return [row[j] for row in self.X]

    @property
    def prevalence(self) -> float:
        return sum(self.y) / len(self.y)


def load_csv(path: str, label: str, drop: list[str] | tuple[str, ...] = ()) -> Dataset:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        if label not in header:
            raise DataError(f"{path}: label column {label!r} not in header {header}")
        unknown = [c for c in drop if c not in header]
        if unknown:
            raise DataError(f"{path}: --drop columns not in header: {unknown}")
        features = [c for c in header if c != label and c not in drop]
        if not features:
            raise DataError(f"{path}: no feature columns left")
        X: list[list[float]] = []
        y: list[int] = []
        for lineno, row in enumerate(reader, start=2):
            raw = row[label].strip()
            if raw not in ("0", "1"):
                raise DataError(f"{path}:{lineno}: label {label}={raw!r} is not 0 or 1")
            vals = []
            for c in features:
                try:
                    vals.append(float(row[c]))
                except (TypeError, ValueError):
                    raise DataError(f"{path}:{lineno}: {c}={row[c]!r} is not a number") from None
            X.append(vals)
            y.append(int(raw))
    if not y:
        raise DataError(f"{path}: no data rows")
    if len(set(y)) < 2:
        raise DataError(f"{path}: label {label!r} has only one class")
    return Dataset(features, X, y)


def check_same_features(train: Dataset, test: Dataset) -> None:
    if train.features != test.features:
        raise DataError(f"train and test columns differ: {train.features} vs {test.features}")
