"""Calibration metrics: Brier score, log loss, ECE/MCE and reliability bins.

All functions take parallel sequences ``probs`` (predicted probability of the
positive class, in [0, 1]) and ``labels`` (0 or 1).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

EPS = 1e-12


def _check(probs: Sequence[float], labels: Sequence[int]) -> None:
    if len(probs) != len(labels):
        raise ValueError(f"length mismatch: {len(probs)} probs vs {len(labels)} labels")
    if not probs:
        raise ValueError("need at least one prediction")
    for p in probs:
        if not 0.0 <= p <= 1.0 or math.isnan(p):
            raise ValueError(f"probability out of range: {p!r}")
    for y in labels:
        if y not in (0, 1):
            raise ValueError(f"label must be 0 or 1, got {y!r}")


def brier_score(probs: Sequence[float], labels: Sequence[int]) -> float:
    """Mean squared error between probability and outcome (lower is better)."""
    _check(probs, labels)
    return sum((p - y) ** 2 for p, y in zip(probs, labels)) / len(probs)


def log_loss(probs: Sequence[float], labels: Sequence[int]) -> float:
    """Mean negative log-likelihood; probabilities are clipped to [EPS, 1-EPS]."""
    _check(probs, labels)
    total = 0.0
    for p, y in zip(probs, labels):
        p = min(max(p, EPS), 1.0 - EPS)
        total -= math.log(p) if y == 1 else math.log(1.0 - p)
    return total / len(probs)


def accuracy(probs: Sequence[float], labels: Sequence[int], threshold: float = 0.5) -> float:
    _check(probs, labels)
    return sum((p >= threshold) == bool(y) for p, y in zip(probs, labels)) / len(probs)


@dataclass(frozen=True)
class Bin:
    lower: float
    upper: float
    count: int
    mean_prob: float
    frac_positive: float

    @property
    def gap(self) -> float:
        """Signed gap: positive means the model is over-confident in this bin."""
        return self.mean_prob - self.frac_positive


def reliability_bins(
    probs: Sequence[float],
    labels: Sequence[int],
    n_bins: int = 10,
    strategy: str = "uniform",
) -> list[Bin]:
    """Group predictions into bins and compare mean confidence with observed rate.

    ``uniform`` uses equal-width bins on [0, 1]; ``quantile`` uses equal-count
    bins (sorted by probability, ties kept together where possible). Empty
    bins are omitted.
    """
    _check(probs, labels)
    if n_bins < 1:
        raise ValueError("n_bins must be >= 1")
    pairs = sorted(zip(probs, labels))
    groups: list[list[tuple[float, int]]]
    if strategy == "uniform":
        groups = [[] for _ in range(n_bins)]
        for p, y in pairs:
            idx = min(int(p * n_bins), n_bins - 1)
            groups[idx].append((p, y))
        edges = [(i / n_bins, (i + 1) / n_bins) for i in range(n_bins)]
    elif strategy == "quantile":
        n = len(pairs)
        groups, edges = [], []
        start = 0
        for i in range(1, n_bins + 1):
            end = round(i * n / n_bins)
            # keep identical probabilities in the same bin
            while 0 < end < n and pairs[end][0] == pairs[end - 1][0]:
                end += 1
            if end > start:
                chunk = pairs[start:end]
                groups.append(chunk)
                edges.append((chunk[0][0], chunk[-1][0]))
                start = end
    else:
        raise ValueError(f"unknown strategy: {strategy!r}")

    bins = []
    for (lo, hi), g in zip(edges, groups):
        if not g:
            continue
        bins.append(
            Bin(
                lower=lo,
                upper=hi,
                count=len(g),
                mean_prob=sum(p for p, _ in g) / len(g),
                frac_positive=sum(y for _, y in g) / len(g),
            )
        )
    return bins


def expected_calibration_error(
    probs: Sequence[float], labels: Sequence[int], n_bins: int = 10, strategy: str = "uniform"
) -> float:
    """Count-weighted mean absolute gap between confidence and observed rate."""
    bins = reliability_bins(probs, labels, n_bins, strategy)
    n = sum(b.count for b in bins)
    return sum(b.count * abs(b.gap) for b in bins) / n


def max_calibration_error(
    probs: Sequence[float], labels: Sequence[int], n_bins: int = 10, strategy: str = "uniform"
) -> float:
    """Largest absolute gap across non-empty bins."""
    return max(abs(b.gap) for b in reliability_bins(probs, labels, n_bins, strategy))


def summarize(probs: Sequence[float], labels: Sequence[int], n_bins: int = 10) -> dict[str, float]:
    """All headline metrics in one dict, rounded for reporting."""
    return {
        "n": len(probs),
        "brier": round(brier_score(probs, labels), 5),
        "log_loss": round(log_loss(probs, labels), 5),
        "ece": round(expected_calibration_error(probs, labels, n_bins), 5),
        "ece_quantile": round(expected_calibration_error(probs, labels, n_bins, "quantile"), 5),
        "mce": round(max_calibration_error(probs, labels, n_bins), 5),
        "accuracy": round(accuracy(probs, labels), 5),
    }
