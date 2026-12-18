"""Placement strategies: modulo, ring with virtual nodes, rendezvous, jump hash.

Every strategy is an immutable value built from a mapping of node name to
weight. ``place(key)`` returns the owning node; ``with_node`` and
``without_node`` return a new strategy so that before/after placements can be
compared side by side.
"""

from __future__ import annotations

import bisect
import math
from dataclasses import dataclass, field
from typing import Mapping

from .hashing import MASK64, hash64, unit_interval


def _validate(nodes: Mapping[str, float]) -> dict[str, float]:
    if not nodes:
        raise ValueError("at least one node is required")
    clean: dict[str, float] = {}
    for name, weight in nodes.items():
        if not isinstance(name, str) or not name:
            raise ValueError(f"node names must be non-empty strings, got {name!r}")
        weight = float(weight)
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"node {name!r} needs a positive weight, got {weight}")
        clean[name] = weight
    return clean


@dataclass(frozen=True)
class Strategy:
    """Common behaviour; subclasses implement ``place``."""

    nodes: dict[str, float]
    name: str = field(default="strategy", init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "nodes", _validate(self.nodes))

    def place(self, key: str) -> str:  # pragma: no cover - abstract
        raise NotImplementedError

    def preference(self, key: str, count: int) -> list[str]:
        """Return ``count`` distinct nodes for replicas, owner first."""
        raise NotImplementedError(f"{self.name} does not support replica lists")

    def _rebuild(self, nodes: dict[str, float]) -> "Strategy":
        return type(self)(nodes)

    def with_node(self, node: str, weight: float = 1.0) -> "Strategy":
        if node in self.nodes:
            raise ValueError(f"node {node!r} already present")
        return self._rebuild({**self.nodes, node: weight})

    def without_node(self, node: str) -> "Strategy":
        if node not in self.nodes:
            raise KeyError(f"unknown node {node!r}")
        remaining = {n: w for n, w in self.nodes.items() if n != node}
        return self._rebuild(remaining)


@dataclass(frozen=True)
class Modulo(Strategy):
    """``hash(key) % N`` over the node list: the baseline that reshuffles.

    Weights are ignored; node order is the insertion order of ``nodes``.
    """

    name: str = field(default="modulo", init=False)

    def place(self, key: str) -> str:
        order = list(self.nodes)
        return order[hash64(key) % len(order)]


@dataclass(frozen=True)
class Ring(Strategy):
    """Consistent hash ring with weighted virtual nodes.

    Each node gets ``round(vnodes * weight)`` points (at least one) on a
    64-bit ring; a key belongs to the first point clockwise from its hash.
    """

    vnodes: int = 100
    name: str = field(default="ring", init=False)
    _points: tuple[int, ...] = field(default=(), init=False, repr=False)
    _owners: tuple[str, ...] = field(default=(), init=False, repr=False)

    def __post_init__(self) -> None:
        super().__post_init__()
        if self.vnodes < 1:
            raise ValueError("vnodes must be at least 1")
        points: list[tuple[int, str]] = []
        for node, weight in self.nodes.items():
            for i in range(max(1, round(self.vnodes * weight))):
                points.append((hash64(node, "vnode", i), node))
        # Sort by point, then name, so a (very unlikely) collision is resolved
        # the same way on every machine.
        points.sort()
        object.__setattr__(self, "_points", tuple(p for p, _ in points))
        object.__setattr__(self, "_owners", tuple(n for _, n in points))

    def _rebuild(self, nodes: dict[str, float]) -> "Ring":
        return Ring(nodes, vnodes=self.vnodes)

    def _index(self, key: str) -> int:
        idx = bisect.bisect_left(self._points, hash64(key))
        return idx % len(self._points)

    def place(self, key: str) -> str:
        return self._owners[self._index(key)]

    def preference(self, key: str, count: int) -> list[str]:
        if count > len(self.nodes):
            raise ValueError(f"asked for {count} replicas but only {len(self.nodes)} nodes")
        start = self._index(key)
        chosen: list[str] = []
        for step in range(len(self._owners)):
            owner = self._owners[(start + step) % len(self._owners)]
            if owner not in chosen:
                chosen.append(owner)
                if len(chosen) == count:
                    break
        return chosen


@dataclass(frozen=True)
class Rendezvous(Strategy):
    """Weighted rendezvous (highest random weight) hashing.

    Score per node is ``-weight / ln(u)`` with ``u`` a per-(node, key)
    uniform value in (0, 1); the highest score wins. This makes a node's
    share proportional to its weight and only moves keys that must move.
    Placement costs O(nodes) per key.
    """

    name: str = field(default="rendezvous", init=False)

    def _scores(self, key: str) -> list[tuple[float, str]]:
        scores = []
        for node, weight in self.nodes.items():
            u = unit_interval(hash64(node, key))
            scores.append((-weight / math.log(u), node))
        scores.sort(key=lambda s: (-s[0], s[1]))
        return scores

    def place(self, key: str) -> str:
        return self._scores(key)[0][1]

    def preference(self, key: str, count: int) -> list[str]:
        if count > len(self.nodes):
            raise ValueError(f"asked for {count} replicas but only {len(self.nodes)} nodes")
        return [node for _, node in self._scores(key)[:count]]


def jump_bucket(key_hash: int, buckets: int) -> int:
    """Jump consistent hash (Lamping and Veach, 2014)."""
    if buckets < 1:
        raise ValueError("buckets must be at least 1")
    b, j = -1, 0
    key = key_hash & MASK64
    while j < buckets:
        b = j
        key = (key * 2862933555777941757 + 1) & MASK64
        j = int((b + 1) * (float(1 << 31) / float((key >> 33) + 1)))
    return b


@dataclass(frozen=True)
class Jump(Strategy):
    """Jump consistent hash over the node list (weights ignored).

    Buckets are numbered by list position, so only adding or removing the
    *last* node is cheap; removing a node in the middle shifts every later
    bucket and moves many keys. The analysis makes that visible.
    """

    name: str = field(default="jump", init=False)

    def place(self, key: str) -> str:
        order = list(self.nodes)
        return order[jump_bucket(hash64(key), len(order))]


STRATEGIES = {
    "modulo": Modulo,
    "ring": Ring,
    "rendezvous": Rendezvous,
    "jump": Jump,
}


def build(kind: str, nodes: Mapping[str, float], vnodes: int = 100) -> Strategy:
    """Construct a strategy by name."""
    if kind not in STRATEGIES:
        raise ValueError(f"unknown strategy {kind!r}; choose from {', '.join(STRATEGIES)}")
    if kind == "ring":
        return Ring(dict(nodes), vnodes=vnodes)
    return STRATEGIES[kind](dict(nodes))
