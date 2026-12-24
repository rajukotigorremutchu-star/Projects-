"""Load and validate randomized-experiment logs for uplift modeling.

A log is a CSV with one row per unit (customer, user, ...): numeric feature
columns, a 0/1 ``treatment`` column (was the unit exposed?) and a 0/1
``outcome`` column (did it convert?). Uplift models are only meaningful when
treatment was assigned at random, which this module cannot check; it does
check the things it can (both arms present, binary columns, numeric
features, a consistent header).
"""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field


class DataError(ValueError):
    """Raised for a log that cannot be used; the message names the line."""


@dataclass
class Dataset:
    feature_names: list[str]
    X: list[list[float]]
    t: list[int]
    y: list[int]
    ids: list[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.y)

    @property
    def treated_share(self) -> float:
        return sum(self.t) / len(self.t)


def _binary(value: str, column: str, line: int) -> int:
    v = value.strip()
    if v not in ("0", "1"):
        raise DataError(f"line {line}: {column} must be 0 or 1, got {value!r}")
    return int(v)


def load_csv(
    path: str,
    treatment_col: str = "treatment",
    outcome_col: str = "outcome",
    id_col: str | None = "customer_id",
    features: list[str] | None = None,
) -> Dataset:
    """Read a log. Feature columns default to every column that is not the
    treatment, outcome or id column, in header order."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        for col in (treatment_col, outcome_col):
            if col not in header:
                raise DataError(f"{path}: missing column {col!r}")
        if id_col is not None and id_col not in header:
            id_col = None
        reserved = {treatment_col, outcome_col, id_col}
        if features is None:
            features = [c for c in header if c not in reserved]
        else:
            unknown = [c for c in features if c not in header]
            if unknown:
                raise DataError(f"{path}: unknown feature columns {unknown}")
        if not features:
            raise DataError(f"{path}: no feature columns")

        ds = Dataset(feature_names=list(features), X=[], t=[], y=[])
        for line, row in enumerate(reader, start=2):
            if None in row:
                raise DataError(f"line {line}: more fields than the header")
            vec = []
            for col in features:
                raw = row[col]
                try:
                    x = float(raw)
                except (TypeError, ValueError):
                    raise DataError(f"line {line}: {col} is not numeric: {raw!r}") from None
                if not math.isfinite(x):
                    raise DataError(f"line {line}: {col} is not finite: {raw!r}")
                vec.append(x)
            ds.X.append(vec)
            ds.t.append(_binary(row[treatment_col] or "", treatment_col, line))
            ds.y.append(_binary(row[outcome_col] or "", outcome_col, line))
            if id_col is not None:
                ds.ids.append(row[id_col])

    if not ds.y:
        raise DataError(f"{path}: no data rows")
    n_t = sum(ds.t)
    if n_t == 0 or n_t == len(ds.t):
        raise DataError(f"{path}: need both treated and control rows (treated={n_t}, total={len(ds.t)})")
    return ds


def summarize(ds: Dataset) -> dict:
    """Arm sizes, conversion rates and the naive average treatment effect
    (difference in conversion rates, valid under randomization)."""
    n_t = sum(ds.t)
    n_c = len(ds.t) - n_t
    conv_t = sum(y for y, t in zip(ds.y, ds.t) if t == 1)
    conv_c = sum(y for y, t in zip(ds.y, ds.t) if t == 0)
    rate_t, rate_c = conv_t / n_t, conv_c / n_c
    return {
        "rows": len(ds),
        "treated": n_t,
        "control": n_c,
        "treated_share": n_t / len(ds),
        "rate_treated": rate_t,
        "rate_control": rate_c,
        "ate": rate_t - rate_c,
    }
