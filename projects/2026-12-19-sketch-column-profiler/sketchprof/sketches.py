"""Mergeable sketches: HyperLogLog distinct counts and Count-Min heavy hitters.

Every sketch here has ``merge`` (combine a sketch of another partition built
with the same parameters) and ``to_dict``/``from_dict`` (JSON-friendly state,
so partitions can be profiled by separate jobs and combined later).
"""

from __future__ import annotations

import math

from sketchprof.hashing import MASK64, hash64, index_pair


class SketchMismatch(ValueError):
    """Raised when merging sketches built with different parameters."""


class HyperLogLog:
    """HyperLogLog distinct counter with 2**p registers.

    Relative standard error is about ``1.04 / sqrt(2**p)``: 1.6% at p=12
    (4096 one-byte registers). Small cardinalities fall back to linear
    counting, which is close to exact while many registers are still empty.
    """

    def __init__(self, p: int = 12, seed: int = 0):
        if not 4 <= p <= 18:
            raise ValueError("p must be between 4 and 18")
        self.p = p
        self.m = 1 << p
        self.seed = seed
        self.registers = bytearray(self.m)

    def add(self, value: str) -> None:
        h = hash64(value, self.seed)
        idx = h >> (64 - self.p)
        rest = (h << self.p) & MASK64
        # rank = position of the first 1-bit in the remaining 64 - p bits
        rank = min(64 - rest.bit_length(), 64 - self.p) + 1
        if rank > self.registers[idx]:
            self.registers[idx] = rank

    def _alpha(self) -> float:
        if self.m == 16:
            return 0.673
        if self.m == 32:
            return 0.697
        if self.m == 64:
            return 0.709
        return 0.7213 / (1 + 1.079 / self.m)

    def estimate(self) -> float:
        inv_sum = sum(2.0 ** -r for r in self.registers)
        raw = self._alpha() * self.m * self.m / inv_sum
        zeros = self.registers.count(0)
        if raw <= 2.5 * self.m and zeros:
            return self.m * math.log(self.m / zeros)
        return raw

    def relative_error(self) -> float:
        """One standard error of the estimate, as a fraction."""
        return 1.04 / math.sqrt(self.m)

    def merge(self, other: "HyperLogLog") -> None:
        if (self.p, self.seed) != (other.p, other.seed):
            raise SketchMismatch("HyperLogLog sketches need the same p and seed")
        self.registers = bytearray(max(a, b) for a, b in zip(self.registers, other.registers))

    def to_dict(self) -> dict:
        return {"p": self.p, "seed": self.seed, "registers": self.registers.hex()}

    @classmethod
    def from_dict(cls, state: dict) -> "HyperLogLog":
        sk = cls(state["p"], state["seed"])
        regs = bytes.fromhex(state["registers"])
        if len(regs) != sk.m:
            raise ValueError("register array has the wrong length")
        sk.registers = bytearray(regs)
        return sk


class CountMinTopK:
    """Count-Min sketch plus a bounded candidate list of the heaviest values.

    Estimates never undercount; with width ``w`` the overcount is at most
    ``e / w * N`` with probability ``1 - exp(-depth)``. The candidate list keeps
    the ``capacity`` values with the highest estimates seen when they arrived,
    so a value that becomes frequent only after being evicted can be missed.
    """

    def __init__(self, width: int = 2048, depth: int = 4, capacity: int = 64, seed: int = 0):
        if width < 1 or depth < 1 or capacity < 1:
            raise ValueError("width, depth and capacity must be positive")
        self.width = width
        self.depth = depth
        self.capacity = capacity
        self.seed = seed
        self.total = 0
        self.table = [[0] * width for _ in range(depth)]
        self.candidates: dict[str, int] = {}

    def _cells(self, value: str):
        h1, h2 = index_pair(value, self.seed)
        return [(row, (h1 + row * h2) % self.width) for row in range(self.depth)]

    def add(self, value: str, count: int = 1) -> None:
        self.total += count
        est = None
        for row, col in self._cells(value):
            self.table[row][col] += count
            cell = self.table[row][col]
            est = cell if est is None else min(est, cell)
        self._offer(value, est)

    def _offer(self, value: str, est: int) -> None:
        if value in self.candidates or len(self.candidates) < self.capacity:
            self.candidates[value] = est
            return
        weakest = min(self.candidates, key=lambda v: (self.candidates[v], v))
        if est > self.candidates[weakest]:
            del self.candidates[weakest]
            self.candidates[value] = est

    def estimate(self, value: str) -> int:
        return min(self.table[row][col] for row, col in self._cells(value))

    def error_bound(self) -> float:
        """Additive overcount bound ``e / width * total`` (holds w.h.p.)."""
        return math.e / self.width * self.total

    def top(self, n: int) -> list[tuple[str, int]]:
        ranked = sorted(((v, self.estimate(v)) for v in self.candidates), key=lambda x: (-x[1], x[0]))
        return ranked[:n]

    def merge(self, other: "CountMinTopK") -> None:
        if (self.width, self.depth, self.seed) != (other.width, other.depth, other.seed):
            raise SketchMismatch("Count-Min sketches need the same width, depth and seed")
        for mine, theirs in zip(self.table, other.table):
            for i, c in enumerate(theirs):
                mine[i] += c
        self.total += other.total
        pool = set(self.candidates) | set(other.candidates)
        ranked = sorted(((v, self.estimate(v)) for v in pool), key=lambda x: (-x[1], x[0]))
        self.candidates = dict(ranked[: self.capacity])

    def to_dict(self) -> dict:
        return {
            "width": self.width, "depth": self.depth, "capacity": self.capacity,
            "seed": self.seed, "total": self.total, "table": self.table,
            "candidates": self.candidates,
        }

    @classmethod
    def from_dict(cls, state: dict) -> "CountMinTopK":
        sk = cls(state["width"], state["depth"], state["capacity"], state["seed"])
        sk.total = state["total"]
        sk.table = [list(row) for row in state["table"]]
        sk.candidates = dict(state["candidates"])
        return sk
