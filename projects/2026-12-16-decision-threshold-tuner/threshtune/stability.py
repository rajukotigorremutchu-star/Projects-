"""How much should you trust a chosen threshold?

* :func:`bootstrap` resamples the validation rows with replacement, re-runs the
  selector on each resample and reports a percentile interval for the threshold
  and for the objective value. A wide interval means the choice is driven by a
  handful of rows.
* :func:`group_report` applies one fixed threshold to each sub-population so a
  threshold that looks fine overall but fails a group is visible.
* :func:`evaluate` applies a fixed threshold to held-out rows.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from threshtune.curve import ThresholdPoint, confusion_at, sweep, validate
from threshtune.select import Selection


def percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolation percentile of already-sorted values, q in [0, 1]."""
    if not sorted_values:
        raise ValueError("no values")
    if len(sorted_values) == 1:
        return sorted_values[0]
    pos = q * (len(sorted_values) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_values[lo]
    frac = pos - lo
    a, b = sorted_values[lo], sorted_values[hi]
    if math.isinf(a) or math.isinf(b):
        return a if frac < 0.5 else b
    return a + (b - a) * frac


@dataclass
class BootstrapResult:
    resamples: int
    infeasible: int
    threshold_low: Optional[float]
    threshold_median: Optional[float]
    threshold_high: Optional[float]
    value_low: Optional[float]
    value_high: Optional[float]
    thresholds: list = field(default_factory=list, repr=False)

    def as_dict(self) -> dict:
        def r(x):
            return None if x is None else round(x, 6)
        return {
            "resamples": self.resamples,
            "infeasible": self.infeasible,
            "threshold_interval": [r(self.threshold_low), r(self.threshold_high)],
            "threshold_median": r(self.threshold_median),
            "value_interval": [r(self.value_low), r(self.value_high)],
        }


def bootstrap(scores: Sequence[float], labels: Sequence[int],
              selector: Callable[[Sequence[ThresholdPoint]], Optional[Selection]],
              resamples: int = 200, confidence: float = 0.9, seed: int = 0) -> BootstrapResult:
    validate(scores, labels)
    if resamples < 1:
        raise ValueError("resamples must be >= 1")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be in (0, 1)")
    rng = random.Random(seed)
    n = len(scores)
    thresholds: list[float] = []
    values: list[float] = []
    infeasible = 0
    for _ in range(resamples):
        idx = [rng.randrange(n) for _ in range(n)]
        sel = selector(sweep([scores[i] for i in idx], [labels[i] for i in idx]))
        if sel is None:
            infeasible += 1
            continue
        thresholds.append(sel.threshold)
        values.append(sel.value)
    if not thresholds:
        return BootstrapResult(resamples, infeasible, None, None, None, None, None)
    thresholds.sort()
    values.sort()
    tail = (1 - confidence) / 2
    return BootstrapResult(
        resamples=resamples,
        infeasible=infeasible,
        threshold_low=percentile(thresholds, tail),
        threshold_median=percentile(thresholds, 0.5),
        threshold_high=percentile(thresholds, 1 - tail),
        value_low=percentile(values, tail),
        value_high=percentile(values, 1 - tail),
        thresholds=thresholds,
    )


def evaluate(scores: Sequence[float], labels: Sequence[int], threshold: float) -> ThresholdPoint:
    validate(scores, labels)
    return confusion_at(scores, labels, threshold)


def group_report(scores: Sequence[float], labels: Sequence[int], groups: Sequence[str],
                 threshold: float) -> dict[str, ThresholdPoint]:
    """Confusion counts at ``threshold`` for each group, in sorted group order."""
    validate(scores, labels)
    if len(groups) != len(scores):
        raise ValueError(f"{len(scores)} scores but {len(groups)} group values")
    buckets: dict[str, tuple[list, list]] = {}
    for s, y, g in zip(scores, labels, groups):
        bucket = buckets.setdefault(g, ([], []))
        bucket[0].append(s)
        bucket[1].append(y)
    return {g: confusion_at(s, y, threshold) for g, (s, y) in sorted(buckets.items())}
