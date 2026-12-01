"""Column profiling and drift report assembly."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .stats import categorical_psi, ks_pvalue, ks_statistic, numeric_psi

STATUS_ORDER = {"drift": 0, "missing_column": 1, "warn": 2, "ok": 3}
STATUS_NAME = {v: k for k, v in STATUS_ORDER.items()}


@dataclass(frozen=True)
class Thresholds:
    """Alert thresholds. PSI 0.1 / 0.25 are the common industry rules of thumb."""

    psi_warn: float = 0.10
    psi_drift: float = 0.25
    ks_alpha: float = 0.01
    missing_delta: float = 0.05
    new_category_share: float = 0.02
    bins: int = 10
    min_rows: int = 30


@dataclass
class ColumnResult:
    name: str
    kind: str
    status: str
    reasons: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"column": self.name, "kind": self.kind, "status": self.status,
                "reasons": self.reasons, "metrics": self.metrics}


def read_columns(path: str | Path) -> dict[str, list[str]]:
    """Read a header-row CSV into column name -> raw string values."""
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.reader(fh)
        try:
            header = next(reader)
        except StopIteration:
            raise ValueError(f"{path}: file is empty") from None
        cols: dict[str, list[str]] = {h: [] for h in header}
        for line_no, row in enumerate(reader, start=2):
            if len(row) != len(header):
                raise ValueError(f"{path}:{line_no}: expected {len(header)} fields, got {len(row)}")
            for h, v in zip(header, row):
                cols[h].append(v.strip())
    return cols


def _to_float(v: str) -> float | None:
    try:
        f = float(v)
    except ValueError:
        return None
    return f if f == f else None  # reject NaN


def infer_kind(values: Sequence[str]) -> str:
    """'numeric' if every non-empty baseline value parses as a number."""
    present = [v for v in values if v != ""]
    if present and all(_to_float(v) is not None for v in present):
        return "numeric"
    return "categorical"


def _missing_rate(values: Sequence[str]) -> float:
    return sum(1 for v in values if v == "") / len(values) if values else 0.0


def compare_column(name: str, base: Sequence[str], cur: Sequence[str],
                   th: Thresholds, kind: str | None = None) -> ColumnResult:
    kind = kind or infer_kind(base)
    res = ColumnResult(name=name, kind=kind, status="ok")
    mb, mc = _missing_rate(base), _missing_rate(cur)
    res.metrics.update(missing_rate_baseline=round(mb, 4), missing_rate_current=round(mc, 4))
    level = 3
    if abs(mc - mb) > th.missing_delta:
        res.reasons.append(f"missing rate changed {mb:.1%} -> {mc:.1%}")
        level = min(level, STATUS_ORDER["warn"])

    b = [v for v in base if v != ""]
    c = [v for v in cur if v != ""]
    if len(b) < th.min_rows or len(c) < th.min_rows:
        res.reasons.append(f"too few non-missing rows to test ({len(b)} baseline, {len(c)} current)")
        res.status = STATUS_NAME[level]
        return res

    if kind == "numeric":
        bf = [float(v) for v in b]
        cf = []
        for v in c:
            f = _to_float(v)
            if f is None:
                res.reasons.append(f"non-numeric value in current data: {v!r}")
                level = min(level, STATUS_ORDER["drift"])
                break
            cf.append(f)
        else:
            psi = numeric_psi(bf, cf, th.bins)
            d = ks_statistic(bf, cf)
            p = ks_pvalue(d, len(bf), len(cf))
            res.metrics.update(psi=round(psi, 4), ks_d=round(d, 4), ks_pvalue=float(f"{p:.4g}"),
                               mean_baseline=round(sum(bf) / len(bf), 4),
                               mean_current=round(sum(cf) / len(cf), 4))
            level = min(level, _psi_level(psi, th, res))
            if p < th.ks_alpha:
                res.reasons.append(f"KS test rejects same distribution (D={d:.3f}, p={p:.2g})")
                level = min(level, STATUS_ORDER["warn"])
    else:
        psi = categorical_psi(b, c)
        seen = set(b)
        new = sorted({v for v in c if v not in seen})
        new_share = sum(1 for v in c if v not in seen) / len(c)
        res.metrics.update(psi=round(psi, 4), new_categories=new[:10],
                           new_category_share=round(new_share, 4))
        level = min(level, _psi_level(psi, th, res))
        if new_share > th.new_category_share:
            res.reasons.append(f"{new_share:.1%} of current rows have unseen categories {new[:5]}")
            level = min(level, STATUS_ORDER["warn"])

    res.status = STATUS_NAME[level]
    return res


def _psi_level(psi: float, th: Thresholds, res: ColumnResult) -> int:
    if psi >= th.psi_drift:
        res.reasons.append(f"PSI {psi:.3f} >= drift threshold {th.psi_drift}")
        return STATUS_ORDER["drift"]
    if psi >= th.psi_warn:
        res.reasons.append(f"PSI {psi:.3f} >= warn threshold {th.psi_warn}")
        return STATUS_ORDER["warn"]
    return STATUS_ORDER["ok"]


def build_report(baseline: dict[str, list[str]], current: dict[str, list[str]],
                 th: Thresholds | None = None, ignore: Sequence[str] = ()) -> dict:
    """Compare every baseline column and return a JSON-ready report."""
    th = th or Thresholds()
    results: list[ColumnResult] = []
    for name, base in baseline.items():
        if name in ignore:
            continue
        if name not in current:
            results.append(ColumnResult(name, infer_kind(base), "missing_column",
                                        ["column absent from current data"]))
            continue
        results.append(compare_column(name, base, current[name], th))
    extra = sorted(set(current) - set(baseline) - set(ignore))
    results.sort(key=lambda r: (STATUS_ORDER[r.status], r.name))
    counts = {s: sum(1 for r in results if r.status == s) for s in STATUS_ORDER}
    return {
        "rows": {"baseline": len(next(iter(baseline.values()), [])),
                 "current": len(next(iter(current.values()), []))},
        "summary": counts,
        "unexpected_columns": extra,
        "columns": [r.to_dict() for r in results],
    }
