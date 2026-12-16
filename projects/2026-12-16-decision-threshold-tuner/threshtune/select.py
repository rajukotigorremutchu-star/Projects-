"""Threshold selection objectives.

Every selector takes the output of :func:`threshtune.curve.sweep` and returns a
:class:`Selection`, or ``None`` when no threshold satisfies a constraint. Ties
on the objective are broken toward the *higher* threshold (fewer positives),
which keeps the choice deterministic and conservative.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from threshtune.curve import ThresholdPoint, sweep

OBJECTIVES = ("cost", "fbeta", "precision", "fpr")


@dataclass(frozen=True)
class CostMatrix:
    """Cost of each outcome per row. Defaults: correct decisions are free."""

    fp: float
    fn: float
    tp: float = 0.0
    tn: float = 0.0

    def total(self, p: ThresholdPoint) -> float:
        return self.tp * p.tp + self.fp * p.fp + self.tn * p.tn + self.fn * p.fn

    def bayes_threshold(self) -> Optional[float]:
        """Optimal cut-off for a *calibrated* probability score, or None if undefined.

        Predict positive when p * (fn - tp) >= (1 - p) * (fp - tn).
        """
        gain = (self.fn - self.tp) + (self.fp - self.tn)
        if gain <= 0:
            return None
        return (self.fp - self.tn) / gain


@dataclass(frozen=True)
class Selection:
    objective: str
    point: ThresholdPoint
    value: float

    @property
    def threshold(self) -> float:
        return self.point.threshold

    def as_dict(self) -> dict:
        return {"objective": self.objective, "value": round(self.value, 6), **self.point.as_dict()}


def _best(points: Sequence[ThresholdPoint], key: Callable[[ThresholdPoint], float],
          objective: str, minimize: bool) -> Optional[Selection]:
    best: Optional[ThresholdPoint] = None
    best_val = math.inf if minimize else -math.inf
    for p in points:
        v = key(p)
        better = v < best_val if minimize else v > best_val
        tie = v == best_val and best is not None and p.threshold > best.threshold
        if better or tie:
            best, best_val = p, v
    return Selection(objective, best, best_val) if best is not None else None


def min_cost(points: Sequence[ThresholdPoint], costs: CostMatrix) -> Selection:
    return _best(points, costs.total, "cost", minimize=True)


def best_fbeta(points: Sequence[ThresholdPoint], beta: float = 1.0) -> Selection:
    if beta <= 0:
        raise ValueError("beta must be positive")
    return _best(points, lambda p: p.f_beta(beta), "fbeta", minimize=False)


def max_recall_at_precision(points: Sequence[ThresholdPoint], min_precision: float) -> Optional[Selection]:
    """Highest recall among thresholds that predict something and meet the precision floor."""
    feasible = [p for p in points if p.predicted_positive and p.precision >= min_precision]
    return _best(feasible, lambda p: p.recall, "precision", minimize=False)


def max_recall_at_fpr(points: Sequence[ThresholdPoint], max_fpr: float) -> Optional[Selection]:
    feasible = [p for p in points if p.fpr <= max_fpr]
    return _best(feasible, lambda p: p.recall, "fpr", minimize=False)


def make_selector(objective: str, *, fp_cost: float = 1.0, fn_cost: float = 1.0,
                  beta: float = 1.0, min_precision: float = 0.9,
                  max_fpr: float = 0.05) -> Callable[[Sequence[ThresholdPoint]], Optional[Selection]]:
    """Bind an objective name and its parameters into a one-argument selector."""
    if objective == "cost":
        costs = CostMatrix(fp=fp_cost, fn=fn_cost)
        return lambda pts: min_cost(pts, costs)
    if objective == "fbeta":
        return lambda pts: best_fbeta(pts, beta)
    if objective == "precision":
        return lambda pts: max_recall_at_precision(pts, min_precision)
    if objective == "fpr":
        return lambda pts: max_recall_at_fpr(pts, max_fpr)
    raise ValueError(f"unknown objective {objective!r}; choose from {', '.join(OBJECTIVES)}")


def select(scores, labels, selector) -> Optional[Selection]:
    return selector(sweep(scores, labels))
