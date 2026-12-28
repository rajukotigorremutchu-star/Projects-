"""Repeated permutation importance, correlated groups and verdicts.

Permutation importance of a column set S on an evaluation table: shuffle the
values of S across rows (one shared permutation for every column in S, so
values inside the group stay together), rescore, and record how much worse
the metric got. Repeating with different permutations gives a spread; the
5th-95th percentile range of the repeats decides the verdict:

    helps     whole range above ``tolerance`` (shuffling consistently hurts
              the model)
    no effect range reaches into [-tolerance, tolerance]
    hurts     whole range below ``-tolerance`` (the model does better
              without it, usually noise it overfitted)

``tolerance`` (default 0.001 metric units) keeps a column whose every
repeat moves the score by a rounding-level amount from being called
"helps" or "hurts".

Two extra flags:

    dominant  (single columns only) mean importance is at least
              ``max_share`` of the model's lift over chance. One column
              carrying almost all the signal is the classic sign of target
              leakage (a field written after the outcome), so the CLI can
              fail on it.
    masked    a correlated group helps, but none of its members helps on its
              own: the members stand in for each other, so single-column
              scores understate them.

Every permutation is seeded from ``(seed, group name, repeat)``, so a
group's numbers do not depend on which other groups were evaluated.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable

from permimp.data import Dataset
from permimp.metrics import Metric

Predict = Callable[[list[list[float]]], list[float]]


def pearson(a: list[float], b: list[float]) -> float:
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 1e-12 or vb <= 1e-12:
        return 0.0
    return cov / math.sqrt(va * vb)


def correlated_groups(ds: Dataset, threshold: float) -> list[tuple[str, ...]]:
    """Connected components of the graph |pearson| >= threshold (size >= 2)."""
    names = ds.features
    parent = list(range(len(names)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    cols = [ds.column(n) for n in names]
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            if abs(pearson(cols[i], cols[j])) >= threshold:
                parent[find(i)] = find(j)
    comps: dict[int, list[str]] = {}
    for i, n in enumerate(names):
        comps.setdefault(find(i), []).append(n)
    return [tuple(c) for c in comps.values() if len(c) >= 2]


def percentile(values: list[float], q: float) -> float:
    s = sorted(values)
    if len(s) == 1:
        return s[0]
    pos = q * (len(s) - 1)
    lo = math.floor(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


@dataclass
class Importance:
    name: str
    columns: tuple[str, ...]
    drops: list[float]
    lift: float
    max_share: float
    tolerance: float = 0.001
    mean: float = 0.0
    std: float = 0.0
    low: float = 0.0
    high: float = 0.0
    share: float | None = None
    verdict: str = ""
    flags: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        n = len(self.drops)
        self.mean = sum(self.drops) / n
        self.std = math.sqrt(sum((d - self.mean) ** 2 for d in self.drops) / (n - 1)) if n > 1 else 0.0
        self.low = percentile(self.drops, 0.05)
        self.high = percentile(self.drops, 0.95)
        self.share = self.mean / self.lift if self.lift > 1e-12 else None
        if self.low > self.tolerance:
            self.verdict = "helps"
        elif self.high < -self.tolerance:
            self.verdict = "hurts"
        else:
            self.verdict = "no effect"
        # Only single columns: a correlated group often carries most of the
        # signal legitimately (it may be the whole model).
        if len(self.columns) == 1 and self.share is not None and self.share >= self.max_share:
            self.flags.append("dominant")

    @property
    def is_group(self) -> bool:
        return len(self.columns) > 1

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "columns": list(self.columns),
            "mean": round(self.mean, 6),
            "std": round(self.std, 6),
            "p05": round(self.low, 6),
            "p95": round(self.high, 6),
            "share_of_lift": None if self.share is None else round(self.share, 4),
            "verdict": self.verdict,
            "flags": self.flags,
        }


def permute_columns(X: list[list[float]], idx: list[int], rng: random.Random) -> list[list[float]]:
    perm = list(range(len(X)))
    rng.shuffle(perm)
    out = [row[:] for row in X]
    for r, src in enumerate(perm):
        for j in idx:
            out[r][j] = X[src][j]
    return out


def permutation_importance(
    predict: Predict,
    ds: Dataset,
    metric: Metric,
    column_sets: list[tuple[str, ...]],
    repeats: int = 30,
    seed: int = 0,
    max_share: float = 0.5,
    tolerance: float = 0.001,
) -> tuple[float, list[Importance]]:
    if repeats < 2:
        raise ValueError("repeats must be at least 2 to measure spread")
    baseline = metric(ds.y, predict(ds.X))
    lift = metric.lift(baseline, ds.y)
    results = []
    for cols in column_sets:
        idx = [ds.features.index(c) for c in cols]
        name = "+".join(cols)
        drops = []
        for r in range(repeats):
            rng = random.Random(f"{seed}:{name}:{r}")
            drops.append(metric.drop(baseline, metric(ds.y, predict(permute_columns(ds.X, idx, rng)))))
        results.append(Importance(name, tuple(cols), drops, lift, max_share, tolerance))
    _flag_masked(results)
    return baseline, results


def _flag_masked(results: list[Importance]) -> None:
    single = {r.columns[0]: r for r in results if not r.is_group}
    for r in results:
        if r.is_group and r.verdict == "helps":
            members = [single[c] for c in r.columns if c in single]
            if members and all(m.verdict != "helps" for m in members):
                r.flags.append("masked")


def audit(
    predict: Predict,
    ds: Dataset,
    metric: Metric,
    repeats: int = 30,
    seed: int = 0,
    group_threshold: float | None = 0.8,
    extra_groups: list[tuple[str, ...]] = (),
    max_share: float = 0.5,
    tolerance: float = 0.001,
) -> dict:
    """Single-column importances plus correlated and user-given groups."""
    for g in extra_groups:
        missing = [c for c in g if c not in ds.features]
        if missing:
            raise ValueError(f"group {'+'.join(g)}: unknown columns {missing}")
    groups = correlated_groups(ds, group_threshold) if group_threshold is not None else []
    for g in extra_groups:
        if tuple(g) not in groups and len(g) > 1:
            groups.append(tuple(g))
    sets = [(f,) for f in ds.features] + groups
    baseline, results = permutation_importance(predict, ds, metric, sets, repeats, seed, max_share, tolerance)
    results.sort(key=lambda r: (-r.mean, r.name))
    return {
        "metric": metric.name,
        "rows": len(ds),
        "repeats": repeats,
        "seed": seed,
        "baseline": baseline,
        "chance": metric.chance(ds.y),
        "lift": metric.lift(baseline, ds.y),
        "max_share": max_share,
        "tolerance": tolerance,
        "groups": ["+".join(g) for g in groups],
        "importances": results,
        "dominant": [r.name for r in results if "dominant" in r.flags],
    }
