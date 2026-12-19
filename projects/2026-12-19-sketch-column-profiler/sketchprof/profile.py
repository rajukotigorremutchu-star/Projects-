"""Column and table profiles built from sketches, mergeable across partitions."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass, field

from sketchprof.sketches import KLL, CountMinTopK, HyperLogLog

NULL_TOKENS = frozenset({"", "null", "NULL", "None", "NA", "N/A", "nan", "NaN"})
STATE_VERSION = 1
NEAR_UNIQUE = 0.95  # distinct / non-null ratio above which top values are hidden


@dataclass(frozen=True)
class Params:
    """Sketch sizes; partitions can only be merged when these match."""

    hll_p: int = 12
    cms_width: int = 2048
    cms_depth: int = 4
    top_capacity: int = 64
    kll_k: int = 200
    seed: int = 0


def parse_number(text: str) -> float | None:
    try:
        x = float(text)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


@dataclass
class ColumnProfile:
    name: str
    params: Params = field(default_factory=Params)
    rows: int = 0
    nulls: int = 0
    numeric: int = 0
    integers: int = 0

    def __post_init__(self):
        p = self.params
        self.distinct = HyperLogLog(p.hll_p, p.seed)
        self.frequent = CountMinTopK(p.cms_width, p.cms_depth, p.top_capacity, p.seed)
        self.quantiles = KLL(p.kll_k, p.seed)

    def add(self, raw: str | None) -> None:
        self.rows += 1
        value = (raw or "").strip()
        if value in NULL_TOKENS:
            self.nulls += 1
            return
        self.distinct.add(value)
        self.frequent.add(value)
        x = parse_number(value)
        if x is not None:
            self.numeric += 1
            self.integers += x.is_integer()
            self.quantiles.add(x)

    @property
    def non_null(self) -> int:
        return self.rows - self.nulls

    def inferred_type(self) -> str:
        if self.non_null == 0:
            return "empty"
        if self.numeric == self.non_null:
            return "integer" if self.integers == self.numeric else "float"
        if self.numeric:
            return "mixed"
        return "string"

    def merge(self, other: "ColumnProfile") -> None:
        if self.params != other.params:
            raise ValueError(f"column {self.name!r}: profiles use different sketch parameters")
        self.rows += other.rows
        self.nulls += other.nulls
        self.numeric += other.numeric
        self.integers += other.integers
        self.distinct.merge(other.distinct)
        self.frequent.merge(other.frequent)
        self.quantiles.merge(other.quantiles)

    def report(self, top: int = 5, qs=(0.5, 0.9, 0.99)) -> dict:
        est = self.distinct.estimate()
        # distinct count can never exceed the non-null count
        est = min(est, self.non_null)
        err = self.distinct.relative_error()
        out = {
            "column": self.name,
            "type": self.inferred_type(),
            "rows": self.rows,
            "nulls": self.nulls,
            "null_rate": round(self.nulls / self.rows, 4) if self.rows else 0.0,
            "distinct_estimate": round(est),
            "distinct_range_2se": [round(est * (1 - 2 * err)), round(min(self.non_null, est * (1 + 2 * err)))],
            "near_unique": False,
            "top_values": [],
        }
        if self.non_null and est >= NEAR_UNIQUE * self.non_null:
            # every value is (almost) unique, so the "heaviest" ones are just
            # Count-Min collisions; listing them would be misleading
            out["near_unique"] = True
        else:
            slack = math.floor(self.frequent.error_bound())
            out["top_values"] = [
                {"value": v, "count_upper": c, "count_lower": max(0, c - slack)}
                for v, c in self.frequent.top(top)
            ]
        if self.numeric:
            k = self.quantiles
            out["numeric"] = {
                "count": self.numeric,
                "min": k.min,
                "max": k.max,
                "quantiles": {f"p{round(q * 100):d}": k.quantile(q) for q in qs},
            }
        return out

    def to_dict(self) -> dict:
        return {
            "name": self.name, "rows": self.rows, "nulls": self.nulls,
            "numeric": self.numeric, "integers": self.integers,
            "hll": self.distinct.to_dict(), "cms": self.frequent.to_dict(),
            "kll": self.quantiles.to_dict(),
        }

    @classmethod
    def from_dict(cls, state: dict, params: Params) -> "ColumnProfile":
        col = cls(state["name"], params, state["rows"], state["nulls"], state["numeric"], state["integers"])
        col.distinct = HyperLogLog.from_dict(state["hll"])
        col.frequent = CountMinTopK.from_dict(state["cms"])
        col.quantiles = KLL.from_dict(state["kll"])
        return col


@dataclass
class TableProfile:
    params: Params = field(default_factory=Params)
    rows: int = 0
    sources: list[str] = field(default_factory=list)
    columns: dict[str, ColumnProfile] = field(default_factory=dict)

    def _column(self, name: str) -> ColumnProfile:
        if name not in self.columns:
            col = ColumnProfile(name, self.params)
            # a column first seen in a later partition was null in earlier rows
            col.rows = col.nulls = self.rows
            self.columns[name] = col
        return self.columns[name]

    def add_row(self, row: dict) -> None:
        for name in row:
            self._column(name)
        for name, col in self.columns.items():
            col.add(row.get(name))
        self.rows += 1

    def add_csv(self, path: str, delimiter: str = ",") -> None:
        with open(path, newline="", encoding="utf-8") as fh:
            reader = csv.DictReader(fh, delimiter=delimiter)
            if not reader.fieldnames:
                raise ValueError(f"{path}: no header row")
            for name in reader.fieldnames:
                self._column(name)
            for row in reader:
                row.pop(None, None)  # extra cells beyond the header
                self.add_row(row)
        self.sources.append(path)

    def merge(self, other: "TableProfile") -> None:
        if self.params != other.params:
            raise ValueError("table profiles use different sketch parameters")
        for name in other.columns:
            self._column(name)
        for name, col in self.columns.items():
            if name in other.columns:
                col.merge(other.columns[name])
            else:
                col.rows += other.rows
                col.nulls += other.rows
        self.rows += other.rows
        self.sources.extend(other.sources)

    def report(self, top: int = 5, qs=(0.5, 0.9, 0.99)) -> dict:
        return {
            "rows": self.rows,
            "sources": self.sources,
            "columns": [col.report(top, qs) for col in self.columns.values()],
        }

    def to_dict(self) -> dict:
        return {
            "version": STATE_VERSION, "params": self.params.__dict__, "rows": self.rows,
            "sources": self.sources, "columns": [c.to_dict() for c in self.columns.values()],
        }

    @classmethod
    def from_dict(cls, state: dict) -> "TableProfile":
        if state.get("version") != STATE_VERSION:
            raise ValueError(f"unsupported state version {state.get('version')!r}")
        params = Params(**state["params"])
        table = cls(params, state["rows"], list(state["sources"]))
        for c in state["columns"]:
            table.columns[c["name"]] = ColumnProfile.from_dict(c, params)
        return table
