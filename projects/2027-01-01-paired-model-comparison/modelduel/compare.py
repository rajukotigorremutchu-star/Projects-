"""Compare model B (candidate) against model A (current) on paired rows.

Every difference is reported as ``improvement``: positive means B is better,
for lower-is-better metrics (Brier) too. One metric is the primary metric;
only it decides the verdict and the gate, so looking at five metrics does
not give five chances to pass.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Sequence

from modelduel.data import Paired
from modelduel.metrics import HIGHER_IS_BETTER, auc, confusion, from_confusion, predict, threshold_metrics
from modelduel.stats import DeLong, McNemar, delong, mcnemar

METRICS = ("auc",) + tuple(HIGHER_IS_BETTER)


@dataclass(frozen=True)
class Interval:
    metric: str
    value_a: float
    value_b: float
    improvement: float   # oriented so that > 0 means B is better
    low: float
    high: float
    method: str          # "delong" or "bootstrap"


@dataclass
class Comparison:
    rows: int
    positives: int
    threshold: float
    confidence: float
    primary: str
    margin: float
    intervals: dict[str, Interval]
    mcnemar: McNemar
    delong: DeLong
    verdict: str = ""
    noninferior: bool = False
    notes: list[str] = field(default_factory=list)

    @property
    def primary_interval(self) -> Interval:
        return self.intervals[self.primary]


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile of an already sorted list, q in [0, 1]."""
    pos = q * (len(sorted_values) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def paired_bootstrap(labels: Sequence[int], scores_a: Sequence[float], scores_b: Sequence[float],
                     threshold: float, reps: int = 1000, seed: int = 0,
                     confidence: float = 0.95) -> dict[str, tuple[float, float]]:
    """Percentile CIs of the oriented improvement for each thresholded metric.

    Rows are resampled together for both models, so the interval reflects
    the correlation between them; resampling each model separately would
    overstate the uncertainty of the difference.
    """
    n = len(labels)
    pa = predict(scores_a, threshold)
    pb = predict(scores_b, threshold)
    sq_a = [(s - y) ** 2 for y, s in zip(labels, scores_a)]
    sq_b = [(s - y) ** 2 for y, s in zip(labels, scores_b)]
    rng = random.Random(seed)
    draws: dict[str, list[float]] = {m: [] for m in HIGHER_IS_BETTER}
    for _ in range(reps):
        idx = [rng.randrange(n) for _ in range(n)]
        ys = [labels[i] for i in idx]
        ma = from_confusion(*confusion(ys, [pa[i] for i in idx]))
        mb = from_confusion(*confusion(ys, [pb[i] for i in idx]))
        for m in ma:
            draws[m].append(mb[m] - ma[m])
        draws["brier"].append((sum(sq_a[i] for i in idx) - sum(sq_b[i] for i in idx)) / n)
    tail = (1 - confidence) / 2
    out = {}
    for m, values in draws.items():
        values.sort()
        out[m] = (_percentile(values, tail), _percentile(values, 1 - tail))
    return out


def compare(data: Paired, threshold: float = 0.5, primary: str = "auc", margin: float = 0.0,
            confidence: float = 0.95, reps: int = 1000, seed: int = 0) -> Comparison:
    if primary not in METRICS:
        raise ValueError(f"unknown metric {primary!r}; choose from {', '.join(METRICS)}")
    if not 0 < confidence < 1:
        raise ValueError("confidence must be between 0 and 1")
    if margin < 0:
        raise ValueError("margin must be >= 0")
    y, a, b = data.labels, data.scores_a, data.scores_b
    dl = delong(y, a, b, confidence)
    mc = mcnemar(y, predict(a, threshold), predict(b, threshold))
    ma = threshold_metrics(y, a, threshold)
    mb = threshold_metrics(y, b, threshold)
    boot = paired_bootstrap(y, a, b, threshold, reps, seed, confidence)

    intervals = {"auc": Interval("auc", dl.auc_a, dl.auc_b, dl.diff, dl.ci_low, dl.ci_high, "delong")}
    for m, higher in HIGHER_IS_BETTER.items():
        improvement = mb[m] - ma[m] if higher else ma[m] - mb[m]
        low, high = boot[m]
        intervals[m] = Interval(m, ma[m], mb[m], improvement, low, high, "bootstrap")

    result = Comparison(len(y), data.positives, threshold, confidence, primary, margin, intervals, mc, dl)
    iv = result.primary_interval
    if iv.low > 0:
        result.verdict = "B better"
    elif iv.high < 0:
        result.verdict = "B worse"
    else:
        result.verdict = "inconclusive"
    result.noninferior = iv.low > -margin

    if mc.discordant < 25:
        result.notes.append(f"only {mc.discordant} rows where the models disagree on correctness; "
                            "McNemar has little power here")
    if min(data.positives, len(y) - data.positives) < 30:
        result.notes.append("fewer than 30 rows in one class; the AUC interval is rough")
    if any(s < 0 or s > 1 for s in a) or any(s < 0 or s > 1 for s in b):
        result.notes.append("scores outside [0, 1]; Brier assumes probabilities")
    # Bootstrap and McNemar answer the accuracy question differently; say so
    # when they disagree at the chosen level instead of hiding one of them.
    acc = intervals["accuracy"]
    boot_sig = acc.low > 0 or acc.high < 0
    mc_sig = mc.p_mid < 1 - confidence
    if boot_sig != mc_sig:
        result.notes.append("the accuracy bootstrap interval and McNemar's mid-p disagree on significance; "
                            "treat the accuracy difference as borderline")
    return result


def gate(result: Comparison, require: str) -> tuple[bool, str]:
    """Return (passed, reason) for ``require`` in none|noninferior|superior."""
    iv = result.primary_interval
    if require == "none":
        return True, "no gate"
    if require == "superior":
        ok = iv.low > 0
        return ok, (f"{iv.metric} improvement lower bound {iv.low:+.4f} "
                    f"{'>' if ok else '<='} 0")
    if require == "noninferior":
        ok = result.noninferior
        return ok, (f"{iv.metric} improvement lower bound {iv.low:+.4f} "
                    f"{'>' if ok else '<='} -margin {-result.margin:+.4f}")
    raise ValueError(f"unknown gate {require!r}")
