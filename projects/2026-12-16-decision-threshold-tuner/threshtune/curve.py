"""Confusion counts and metrics at every candidate threshold.

A row is predicted positive when ``score >= threshold``. The candidate thresholds
are the distinct observed scores plus ``+inf`` (predict nothing positive), so the
sweep covers every distinct confusion matrix the data allows.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence


@dataclass(frozen=True)
class ThresholdPoint:
    threshold: float
    tp: int
    fp: int
    tn: int
    fn: int

    @property
    def n(self) -> int:
        return self.tp + self.fp + self.tn + self.fn

    @property
    def predicted_positive(self) -> int:
        return self.tp + self.fp

    @property
    def precision(self) -> float:
        """Precision; defined as 1.0 when nothing is predicted positive."""
        denom = self.tp + self.fp
        return self.tp / denom if denom else 1.0

    @property
    def recall(self) -> float:
        denom = self.tp + self.fn
        return self.tp / denom if denom else 0.0

    @property
    def fpr(self) -> float:
        denom = self.fp + self.tn
        return self.fp / denom if denom else 0.0

    @property
    def positive_rate(self) -> float:
        return self.predicted_positive / self.n if self.n else 0.0

    def f_beta(self, beta: float = 1.0) -> float:
        b2 = beta * beta
        denom = (1 + b2) * self.tp + b2 * self.fn + self.fp
        return (1 + b2) * self.tp / denom if denom else 0.0

    def as_dict(self) -> dict:
        return {
            "threshold": self.threshold,
            "tp": self.tp, "fp": self.fp, "tn": self.tn, "fn": self.fn,
            "precision": round(self.precision, 6),
            "recall": round(self.recall, 6),
            "fpr": round(self.fpr, 6),
            "positive_rate": round(self.positive_rate, 6),
        }


def validate(scores: Sequence[float], labels: Sequence[int]) -> None:
    if len(scores) != len(labels):
        raise ValueError(f"{len(scores)} scores but {len(labels)} labels")
    if not scores:
        raise ValueError("no rows")
    for i, (s, y) in enumerate(zip(scores, labels)):
        if y not in (0, 1):
            raise ValueError(f"row {i}: label must be 0 or 1, got {y!r}")
        if not isinstance(s, (int, float)) or math.isnan(s) or math.isinf(s):
            raise ValueError(f"row {i}: score must be a finite number, got {s!r}")


def confusion_at(scores: Sequence[float], labels: Sequence[int], threshold: float) -> ThresholdPoint:
    tp = fp = tn = fn = 0
    for s, y in zip(scores, labels):
        if s >= threshold:
            if y:
                tp += 1
            else:
                fp += 1
        elif y:
            fn += 1
        else:
            tn += 1
    return ThresholdPoint(threshold, tp, fp, tn, fn)


def sweep(scores: Sequence[float], labels: Sequence[int]) -> list[ThresholdPoint]:
    """Return one point per distinct threshold, from highest to lowest.

    Runs in O(n log n): rows are sorted by score descending and counts are
    accumulated, emitting a point after each group of tied scores.
    """
    validate(scores, labels)
    pos = sum(labels)
    neg = len(labels) - pos
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    points = [ThresholdPoint(math.inf, 0, 0, neg, pos)]
    tp = fp = 0
    i = 0
    while i < len(order):
        current = scores[order[i]]
        while i < len(order) and scores[order[i]] == current:
            if labels[order[i]]:
                tp += 1
            else:
                fp += 1
            i += 1
        points.append(ThresholdPoint(float(current), tp, fp, neg - fp, pos - tp))
    return points
