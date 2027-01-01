"""Paired significance tests for two models scored on the same rows.

McNemar's test compares thresholded predictions using only the rows where
the two models disagree on correctness. DeLong's test compares two ROC AUCs
computed on the same rows, using the covariance between them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import NormalDist
from typing import Sequence

from modelduel.metrics import midranks

_STD = NormalDist()


@dataclass(frozen=True)
class McNemar:
    a_only: int          # rows model A got right and model B got wrong
    b_only: int          # rows model B got right and model A got wrong
    both_right: int
    both_wrong: int
    p_exact: float       # two-sided exact binomial p on the disagreements
    p_mid: float         # mid-p variant: less conservative, close to nominal size

    @property
    def discordant(self) -> int:
        return self.a_only + self.b_only


def _binom_half_pmf(k: int, n: int) -> float:
    """P(X = k) for X ~ Binomial(n, 0.5), computed in log space."""
    return math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) - n * math.log(2))


def mcnemar(labels: Sequence[int], preds_a: Sequence[int], preds_b: Sequence[int]) -> McNemar:
    a_only = b_only = both_right = both_wrong = 0
    for y, pa, pb in zip(labels, preds_a, preds_b):
        ra, rb = pa == y, pb == y
        if ra and rb:
            both_right += 1
        elif ra:
            a_only += 1
        elif rb:
            b_only += 1
        else:
            both_wrong += 1
    n = a_only + b_only
    if n == 0:
        return McNemar(a_only, b_only, both_right, both_wrong, 1.0, 1.0)
    k = min(a_only, b_only)
    tail = sum(_binom_half_pmf(i, n) for i in range(k + 1))
    p_exact = min(1.0, 2 * tail)
    p_mid = min(1.0, 2 * (tail - 0.5 * _binom_half_pmf(k, n)))
    return McNemar(a_only, b_only, both_right, both_wrong, p_exact, p_mid)


@dataclass(frozen=True)
class DeLong:
    auc_a: float
    auc_b: float
    diff: float          # auc_b - auc_a
    se: float
    ci_low: float
    ci_high: float
    z: float
    p: float             # two-sided
    correlation: float   # correlation of the two AUC estimates


def _components(labels: Sequence[int], scores: Sequence[float]) -> tuple[list[float], list[float]]:
    """DeLong structural components via midranks (Sun & Xu, 2014).

    v10[i] is the share of negatives that positive i outranks, v01[j] the
    share of positives that outrank negative j; ties count one half. Both
    average to the AUC.
    """
    pos = [s for s, y in zip(scores, labels) if y]
    neg = [s for s, y in zip(scores, labels) if not y]
    m, n = len(pos), len(neg)
    all_ranks = midranks(pos + neg)
    pos_ranks = midranks(pos)
    neg_ranks = midranks(neg)
    v10 = [(all_ranks[i] - pos_ranks[i]) / n for i in range(m)]
    v01 = [1 - (all_ranks[m + j] - neg_ranks[j]) / m for j in range(n)]
    return v10, v01


def _cov(x: Sequence[float], y: Sequence[float]) -> float:
    k = len(x)
    if k < 2:
        return 0.0
    mx, my = sum(x) / k, sum(y) / k
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (k - 1)


def delong(labels: Sequence[int], scores_a: Sequence[float], scores_b: Sequence[float],
           confidence: float = 0.95) -> DeLong:
    a10, a01 = _components(labels, scores_a)
    b10, b01 = _components(labels, scores_b)
    m, n = len(a10), len(a01)
    if m == 0 or n == 0:
        raise ValueError("DeLong's test needs both classes")
    auc_a, auc_b = sum(a10) / m, sum(b10) / m
    var_a = _cov(a10, a10) / m + _cov(a01, a01) / n
    var_b = _cov(b10, b10) / m + _cov(b01, b01) / n
    cov_ab = _cov(a10, b10) / m + _cov(a01, b01) / n
    var_diff = max(var_a + var_b - 2 * cov_ab, 0.0)
    se = math.sqrt(var_diff)
    diff = auc_b - auc_a
    zcrit = _STD.inv_cdf(0.5 + confidence / 2)
    if se == 0.0:
        z, p = (0.0, 1.0) if diff == 0 else (math.copysign(math.inf, diff), 0.0)
    else:
        z = diff / se
        p = 2 * (1 - _STD.cdf(abs(z)))
    corr = cov_ab / math.sqrt(var_a * var_b) if var_a > 0 and var_b > 0 else 0.0
    return DeLong(auc_a, auc_b, diff, se, diff - zcrit * se, diff + zcrit * se, z, p, corr)
