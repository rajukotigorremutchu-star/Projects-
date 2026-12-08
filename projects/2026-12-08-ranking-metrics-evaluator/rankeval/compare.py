"""Paired comparison of two runs on one metric.

Both runs are scored on the same queries, so the right unit of analysis is the
per-query difference ``b - a``. Three views are reported:

* win / tie / loss counts (ties use a small tolerance so float noise is not a "win");
* a paired bootstrap confidence interval for the mean difference (resample
  queries with replacement, percentile interval);
* a two-sided paired randomization test (randomly swap a/b per query, i.e. flip
  the sign of each difference). With few queries every sign pattern is enumerated
  and the p-value is exact; otherwise ``permutations`` random flips are drawn.

All randomness comes from a ``random.Random(seed)`` so results are reproducible.
"""

from __future__ import annotations

import itertools
import random
from dataclasses import asdict, dataclass

from rankeval.io import Qrels, Run
from rankeval.metrics import evaluate_run

TIE_TOLERANCE = 1e-12
EXACT_LIMIT = 16  # 2**16 sign patterns is cheap to enumerate


@dataclass
class Comparison:
    metric: str
    queries: int
    mean_a: float
    mean_b: float
    mean_diff: float
    ci_low: float
    ci_high: float
    confidence: float
    p_value: float
    exact: bool
    wins: int
    ties: int
    losses: int

    def to_dict(self) -> dict:
        return asdict(self)


def bootstrap_ci(diffs: list[float], rng: random.Random, samples: int = 2000, confidence: float = 0.95):
    if not diffs:
        return 0.0, 0.0
    n = len(diffs)
    means = sorted(sum(rng.choice(diffs) for _ in range(n)) / n for _ in range(samples))
    alpha = (1 - confidence) / 2
    low = means[int(alpha * (samples - 1))]
    high = means[int(round((1 - alpha) * (samples - 1)))]
    return low, high


def randomization_p_value(diffs: list[float], rng: random.Random, permutations: int = 10000):
    """Two-sided p-value for H0: the mean difference is zero. Returns (p, exact)."""
    n = len(diffs)
    if n == 0:
        return 1.0, True
    observed = abs(sum(diffs))
    if n <= EXACT_LIMIT:
        patterns = itertools.product((1, -1), repeat=n)
        total = 2**n
        extreme = sum(1 for signs in patterns if abs(sum(s * d for s, d in zip(signs, diffs))) >= observed - TIE_TOLERANCE)
        return extreme / total, True
    extreme = 0
    for _ in range(permutations):
        flipped = sum(d if rng.random() < 0.5 else -d for d in diffs)
        if abs(flipped) >= observed - TIE_TOLERANCE:
            extreme += 1
    # add-one smoothing: the observed assignment is one of the permutations
    return (extreme + 1) / (permutations + 1), False


def compare_runs(
    qrels: Qrels,
    run_a: Run,
    run_b: Run,
    metric: str = "ndcg@10",
    ks: tuple[int, ...] = (5, 10),
    rel_threshold: int = 1,
    seed: int = 0,
    bootstrap_samples: int = 2000,
    permutations: int = 10000,
    confidence: float = 0.95,
) -> Comparison:
    result_a = evaluate_run(qrels, run_a, ks, rel_threshold)
    result_b = evaluate_run(qrels, run_b, ks, rel_threshold)
    if metric not in result_a.means:
        raise ValueError(f"unknown metric {metric!r}; choose from {sorted(result_a.means)}")
    queries = sorted(result_a.per_query)  # same qrels -> same evaluated queries for both runs
    diffs = [result_b.per_query[q][metric] - result_a.per_query[q][metric] for q in queries]
    rng = random.Random(seed)
    low, high = bootstrap_ci(diffs, rng, bootstrap_samples, confidence)
    p_value, exact = randomization_p_value(diffs, rng, permutations)
    n = len(diffs)
    return Comparison(
        metric=metric,
        queries=n,
        mean_a=result_a.means[metric],
        mean_b=result_b.means[metric],
        mean_diff=sum(diffs) / n if n else 0.0,
        ci_low=low,
        ci_high=high,
        confidence=confidence,
        p_value=p_value,
        exact=exact,
        wins=sum(1 for d in diffs if d > TIE_TOLERANCE),
        ties=sum(1 for d in diffs if abs(d) <= TIE_TOLERANCE),
        losses=sum(1 for d in diffs if d < -TIE_TOLERANCE),
    )
