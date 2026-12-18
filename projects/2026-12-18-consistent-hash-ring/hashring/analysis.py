"""Load-balance and key-movement analysis over placement strategies."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Sequence

from .strategies import Strategy


@dataclass(frozen=True)
class Balance:
    """How evenly keys landed, relative to each node's weighted fair share."""

    counts: dict[str, int]
    expected: dict[str, float]
    max_over_fair: float  # worst node's load / its fair share (1.0 is perfect)
    min_over_fair: float
    cv: float  # coefficient of variation of load / fair share across nodes


def balance(strategy: Strategy, keys: Sequence[str], weighted: bool = True) -> Balance:
    """Count keys per node and compare with the fair share.

    With ``weighted=False`` every node's fair share is equal, which is the
    right yardstick for strategies that ignore weights (modulo, jump).
    """
    if not keys:
        raise ValueError("need at least one key")
    counts = Counter(strategy.place(k) for k in keys)
    weights = strategy.nodes if weighted else {n: 1.0 for n in strategy.nodes}
    total_w = sum(weights.values())
    expected = {n: len(keys) * w / total_w for n, w in weights.items()}
    ratios = [counts.get(n, 0) / expected[n] for n in strategy.nodes]
    mean = sum(ratios) / len(ratios)
    var = sum((r - mean) ** 2 for r in ratios) / len(ratios)
    return Balance(
        counts={n: counts.get(n, 0) for n in strategy.nodes},
        expected=expected,
        max_over_fair=max(ratios),
        min_over_fair=min(ratios),
        cv=math.sqrt(var) / mean if mean else 0.0,
    )


@dataclass(frozen=True)
class Movement:
    """What changed between two placements of the same keys."""

    total: int
    moved: int
    flows: dict[tuple[str, str], int]  # (from, to) -> keys
    minimum: int  # fair-share target; a hard floor only for removals

    @property
    def moved_fraction(self) -> float:
        return self.moved / self.total

    @property
    def excess(self) -> int:
        """Keys moved beyond the minimum (0 for an ideal strategy)."""
        return max(0, self.moved - self.minimum)


def movement(
    before: Strategy, after: Strategy, keys: Sequence[str], weighted: bool = True
) -> Movement:
    """Compare placements of ``keys`` under ``before`` and ``after``.

    ``minimum`` is the fair-share target: the larger of the keys owned by
    removed nodes and the keys that nodes below their fair share under
    ``after`` must receive. Keys owned by a removed node always move, so for
    removals it is a hard floor. For additions it is not: a strategy can
    move fewer keys by leaving the new node under-loaded, which then shows
    up in ``balance`` rather than here. Measured by actual placement counts,
    so it reflects this key sample. Use ``weighted=False`` for strategies
    that ignore weights.
    """
    if not keys:
        raise ValueError("need at least one key")
    flows: Counter[tuple[str, str]] = Counter()
    old_counts: Counter[str] = Counter()
    new_counts: Counter[str] = Counter()
    for key in keys:
        a, b = before.place(key), after.place(key)
        old_counts[a] += 1
        new_counts[b] += 1
        if a != b:
            flows[(a, b)] += 1
    removed = set(before.nodes) - set(after.nodes)
    must_leave = sum(old_counts[n] for n in removed)
    weights = after.nodes if weighted else {n: 1.0 for n in after.nodes}
    total_w = sum(weights.values())
    must_arrive = 0
    for node, weight in weights.items():
        fair = len(keys) * weight / total_w
        must_arrive += max(0, math.floor(fair) - old_counts.get(node, 0))
    # Arrivals at new or grown nodes and departures from removed nodes can be
    # the same keys, so the bound is the larger of the two, not the sum.
    minimum = max(must_leave, must_arrive)
    return Movement(
        total=len(keys),
        moved=sum(flows.values()),
        flows=dict(sorted(flows.items())),
        minimum=minimum,
    )


def replica_overlap(before: Strategy, after: Strategy, keys: Iterable[str], count: int) -> float:
    """Average fraction of each key's replica set that survives a change."""
    keys = list(keys)
    if not keys:
        raise ValueError("need at least one key")
    kept = 0
    for key in keys:
        kept += len(set(before.preference(key, count)) & set(after.preference(key, count)))
    return kept / (len(keys) * count)
