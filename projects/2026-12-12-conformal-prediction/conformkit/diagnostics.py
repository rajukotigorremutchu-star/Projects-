"""Coverage diagnostics for conformal intervals and prediction sets.

Split conformal only guarantees *marginal* coverage. These helpers report
coverage overall and per group so you can see where a predictor under-covers
(for example a hard sub-population) even when the overall number looks fine.
"""

from __future__ import annotations

import math
from collections import defaultdict
from typing import Dict, List, Optional, Sequence, Tuple


def interval_coverage(y: Sequence[float], intervals: Sequence[Tuple[float, float]]) -> float:
    if len(y) != len(intervals):
        raise ValueError("y and intervals must have the same length")
    if not y:
        raise ValueError("no rows to evaluate")
    hits = sum(1 for v, (lo, hi) in zip(y, intervals) if lo <= v <= hi)
    return hits / len(y)


def mean_width(intervals: Sequence[Tuple[float, float]]) -> float:
    if not intervals:
        raise ValueError("no intervals")
    return sum(hi - lo for lo, hi in intervals) / len(intervals)


def set_coverage(labels: Sequence[str], sets: Sequence[Sequence[str]]) -> float:
    if len(labels) != len(sets):
        raise ValueError("labels and sets must have the same length")
    if not labels:
        raise ValueError("no rows to evaluate")
    return sum(1 for y, s in zip(labels, sets) if y in s) / len(labels)


def set_size_histogram(sets: Sequence[Sequence[str]]) -> Dict[int, int]:
    hist: Dict[int, int] = defaultdict(int)
    for s in sets:
        hist[len(s)] += 1
    return dict(sorted(hist.items()))


def binomial_band(n: int, target: float, z: float = 1.96) -> Tuple[float, float]:
    """Normal-approximation band for empirical coverage of ``n`` rows at ``target``.

    Used only to flag groups whose coverage is far from target; it is not an
    exact test and is loose for small ``n``.
    """
    if n <= 0:
        raise ValueError("n must be positive")
    half = z * math.sqrt(target * (1.0 - target) / n)
    return max(0.0, target - half), min(1.0, target + half)


def group_report(
    hits: Sequence[bool],
    sizes: Sequence[float],
    groups: Sequence[str],
    target: float,
    min_rows: int = 20,
) -> List[Dict[str, object]]:
    """Per-group coverage, mean size and a status flag.

    ``hits`` says whether each row was covered; ``sizes`` is the interval width or
    set size. Status is ``under`` / ``over`` when coverage falls outside the
    binomial band around ``target``, ``ok`` inside it, and ``few_rows`` when the
    group is too small to judge.
    """
    if not len(hits) == len(sizes) == len(groups):
        raise ValueError("hits, sizes and groups must have the same length")
    acc: Dict[str, List[Tuple[bool, float]]] = defaultdict(list)
    for h, s, g in zip(hits, sizes, groups):
        acc[g].append((bool(h), float(s)))
    rows = []
    for g in sorted(acc):
        items = acc[g]
        n = len(items)
        cov = sum(1 for h, _ in items if h) / n
        size = sum(s for _, s in items) / n
        lo, hi = binomial_band(n, target)
        if n < min_rows:
            status = "few_rows"
        elif cov < lo:
            status = "under"
        elif cov > hi:
            status = "over"
        else:
            status = "ok"
        rows.append({"group": g, "n": n, "coverage": round(cov, 4),
                     "mean_size": round(size, 4), "status": status})
    return rows


def summarize_intervals(
    y: Sequence[float],
    intervals: Sequence[Tuple[float, float]],
    alpha: float,
    groups: Optional[Sequence[str]] = None,
) -> Dict[str, object]:
    hits = [lo <= v <= hi for v, (lo, hi) in zip(y, intervals)]
    widths = [hi - lo for lo, hi in intervals]
    out: Dict[str, object] = {
        "n": len(y),
        "target": round(1 - alpha, 4),
        "coverage": round(interval_coverage(y, intervals), 4),
        "mean_width": round(mean_width(intervals), 4),
    }
    if groups is not None:
        out["groups"] = group_report(hits, widths, groups, 1 - alpha)
    return out


def summarize_sets(
    labels: Sequence[str],
    sets: Sequence[Sequence[str]],
    alpha: float,
    groups: Optional[Sequence[str]] = None,
) -> Dict[str, object]:
    hits = [y in s for y, s in zip(labels, sets)]
    sizes = [len(s) for s in sets]
    out: Dict[str, object] = {
        "n": len(labels),
        "target": round(1 - alpha, 4),
        "coverage": round(set_coverage(labels, sets), 4),
        "mean_set_size": round(sum(sizes) / len(sizes), 4),
        "empty_sets": sum(1 for s in sets if not s),
        "size_histogram": set_size_histogram(sets),
    }
    if groups is not None:
        out["groups"] = group_report(hits, sizes, groups, 1 - alpha)
    return out
