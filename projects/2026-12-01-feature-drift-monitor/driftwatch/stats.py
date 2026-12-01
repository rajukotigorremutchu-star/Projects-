"""Drift statistics: PSI and two-sample Kolmogorov-Smirnov.

Everything here is pure Python on plain lists so the maths is easy to audit.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections import Counter
from typing import Iterable, Sequence

# Added to every bin share before taking logs, so an empty bin on one side
# gives a large but finite PSI term instead of infinity.
EPSILON = 1e-4


def quantile_edges(values: Sequence[float], bins: int = 10) -> list[float]:
    """Inner cut points that split ``values`` into ``bins`` equal-count groups.

    Duplicate cut points (heavy ties) are dropped, so fewer bins may result.
    Uses the "lower" quantile rule: the edge is an observed value.
    """
    if bins < 2:
        raise ValueError("bins must be at least 2")
    data = sorted(values)
    if not data:
        raise ValueError("cannot build bins from an empty sample")
    edges: list[float] = []
    n = len(data)
    for i in range(1, bins):
        edge = data[min(n - 1, (i * n) // bins)]
        if not edges or edge > edges[-1]:
            edges.append(edge)
    # An edge equal to the minimum would create an always-empty first bin.
    return [e for e in edges if e > data[0]]


def bin_shares(values: Iterable[float], edges: Sequence[float]) -> list[float]:
    """Share of ``values`` in each bin defined by inner ``edges``.

    Bin i holds edges[i-1] <= x < edges[i]; the outer bins are open-ended,
    so values outside the baseline range still land somewhere.
    """
    counts = [0] * (len(edges) + 1)
    total = 0
    for v in values:
        counts[bisect_right(edges, v)] += 1
        total += 1
    if total == 0:
        raise ValueError("cannot compute shares of an empty sample")
    return [c / total for c in counts]


def psi_from_shares(expected: Sequence[float], actual: Sequence[float]) -> float:
    """Population Stability Index between two aligned share vectors."""
    if len(expected) != len(actual):
        raise ValueError("share vectors must have the same length")
    total = 0.0
    for e, a in zip(expected, actual):
        e += EPSILON
        a += EPSILON
        total += (a - e) * math.log(a / e)
    return total


def numeric_psi(baseline: Sequence[float], current: Sequence[float], bins: int = 10) -> float:
    """PSI of a numeric feature, binned on baseline quantiles."""
    edges = quantile_edges(baseline, bins)
    return psi_from_shares(bin_shares(baseline, edges), bin_shares(current, edges))


def categorical_psi(baseline: Sequence[str], current: Sequence[str]) -> float:
    """PSI of a categorical feature over the union of observed categories."""
    if not baseline or not current:
        raise ValueError("cannot compute PSI of an empty sample")
    b, c = Counter(baseline), Counter(current)
    cats = sorted(set(b) | set(c))
    nb, nc = len(baseline), len(current)
    return psi_from_shares([b[k] / nb for k in cats], [c[k] / nc for k in cats])


def ks_statistic(a: Sequence[float], b: Sequence[float]) -> float:
    """Largest gap between the two empirical CDFs (two-sample KS D)."""
    if not a or not b:
        raise ValueError("cannot compute KS on an empty sample")
    xs, ys = sorted(a), sorted(b)
    n, m = len(xs), len(ys)
    i = j = 0
    d = 0.0
    while i < n and j < m:
        x = min(xs[i], ys[j])
        # Advance past every tie at x on both sides before comparing CDFs.
        while i < n and xs[i] == x:
            i += 1
        while j < m and ys[j] == x:
            j += 1
        d = max(d, abs(i / n - j / m))
    return d


def ks_pvalue(d: float, n: int, m: int) -> float:
    """Asymptotic two-sided p-value for KS statistic ``d``.

    Uses the Kolmogorov distribution with Stephens' small-sample correction.
    It is an approximation; it is conservative-ish for small n and m.
    """
    if d <= 0:
        return 1.0
    ne = n * m / (n + m)
    sq = math.sqrt(ne)
    lam = (sq + 0.12 + 0.11 / sq) * d
    total = 0.0
    for k in range(1, 101):
        term = 2 * (-1) ** (k - 1) * math.exp(-2 * k * k * lam * lam)
        total += term
        if abs(term) < 1e-12:
            break
    return min(1.0, max(0.0, total))
