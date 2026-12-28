"""Scoring metrics and their chance levels.

Each metric knows its direction, so importance is always reported as "how
much worse the model got" (positive = the feature helped).

Chance level is the score of a model that ignores every feature:
    auc       0.5
    accuracy  majority-class rate of the evaluation labels
    log_loss  log loss of always predicting the evaluation prevalence
The gap between the baseline score and chance is the model's *lift*; a
feature's share of lift is ``importance / lift``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable


def roc_auc(y: list[int], scores: list[float]) -> float:
    """Mann-Whitney AUC with average ranks for tied scores."""
    pos = sum(y)
    neg = len(y) - pos
    if pos == 0 or neg == 0:
        raise ValueError("AUC needs both classes")
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg = (i + j) / 2 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    rank_sum = sum(r for r, t in zip(ranks, y) if t == 1)
    return (rank_sum - pos * (pos + 1) / 2) / (pos * neg)


def accuracy(y: list[int], scores: list[float], threshold: float = 0.5) -> float:
    return sum((s >= threshold) == bool(t) for t, s in zip(y, scores)) / len(y)


def log_loss(y: list[int], scores: list[float], eps: float = 1e-12) -> float:
    total = 0.0
    for t, s in zip(y, scores):
        s = min(max(s, eps), 1 - eps)
        total -= t * math.log(s) + (1 - t) * math.log(1 - s)
    return total / len(y)


@dataclass(frozen=True)
class Metric:
    name: str
    fn: Callable[[list[int], list[float]], float]
    greater_is_better: bool

    def __call__(self, y: list[int], scores: list[float]) -> float:
        return self.fn(y, scores)

    def chance(self, y: list[int]) -> float:
        prev = sum(y) / len(y)
        if self.name == "auc":
            return 0.5
        if self.name == "accuracy":
            return max(prev, 1 - prev)
        return self.fn(y, [prev] * len(y))

    def drop(self, baseline: float, permuted: float) -> float:
        """Positive when the permuted score is worse than the baseline."""
        return baseline - permuted if self.greater_is_better else permuted - baseline

    def lift(self, baseline: float, y: list[int]) -> float:
        """How much better than chance the baseline is (positive = better)."""
        return self.drop(baseline, self.chance(y))


METRICS = {
    "auc": Metric("auc", roc_auc, True),
    "accuracy": Metric("accuracy", accuracy, True),
    "log_loss": Metric("log_loss", log_loss, False),
}


def get_metric(name: str) -> Metric:
    try:
        return METRICS[name]
    except KeyError:
        raise ValueError(f"unknown metric {name!r}; choose from {sorted(METRICS)}") from None
