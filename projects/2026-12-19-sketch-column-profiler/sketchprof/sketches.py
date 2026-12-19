"""Mergeable sketches: HyperLogLog, Count-Min heavy hitters and KLL quantiles.

Every sketch here has ``merge`` (combine a sketch of another partition built
with the same parameters) and ``to_dict``/``from_dict`` (JSON-friendly state,
so partitions can be profiled by separate jobs and combined later).
"""

from __future__ import annotations

import math
import random

from sketchprof.hashing import MASK64, hash64, row_hashes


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
        if width < 1 or capacity < 1 or not 1 <= depth <= 16:
            raise ValueError("width and capacity must be positive and depth within 1..16")
        self.width = width
        self.depth = depth
        self.capacity = capacity
        self.seed = seed
        self.total = 0
        self.table = [[0] * width for _ in range(depth)]
        self.candidates: dict[str, int] = {}

    def _cells(self, value: str):
        hashes = row_hashes(value, self.depth, self.seed)
        return [(row, h % self.width) for row, h in enumerate(hashes)]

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


class KLL:
    """KLL quantile sketch (Karnin, Lang and Liberty, 2016) for floats.

    Level ``h`` holds items of weight ``2**h``. When the sketch is full, the
    lowest over-capacity level is sorted and every second item (random offset)
    is promoted one level up, halving its count while doubling its weight.
    Lower levels get geometrically smaller capacities (factor 2/3), so memory
    stays around ``3k`` items. Rank error is roughly ``1.7 / k`` (about 0.85%
    at k=200), not a guaranteed bound.

    The random offsets come from a seeded ``random.Random`` so the same input
    order always produces the same sketch.
    """

    C = 2.0 / 3.0

    def __init__(self, k: int = 200, seed: int = 0):
        if k < 8:
            raise ValueError("k must be at least 8")
        self.k = k
        self.seed = seed
        self.n = 0
        self.min = math.inf
        self.max = -math.inf
        self.levels: list[list[float]] = [[]]
        self._rng = _rng(seed, 0)

    def _capacity(self, level: int) -> int:
        depth = len(self.levels) - level - 1
        return max(2, int(math.ceil(self.k * self.C ** depth)))

    def _max_size(self) -> int:
        return sum(self._capacity(h) for h in range(len(self.levels)))

    def size(self) -> int:
        return sum(len(level) for level in self.levels)

    def add(self, x: float) -> None:
        x = float(x)
        if math.isnan(x):
            raise ValueError("KLL does not accept NaN")
        self.n += 1
        self.min = min(self.min, x)
        self.max = max(self.max, x)
        self.levels[0].append(x)
        if self.size() >= self._max_size():
            self._compress()

    def _compress(self) -> None:
        for h in range(len(self.levels)):
            if len(self.levels[h]) >= self._capacity(h):
                if h + 1 == len(self.levels):
                    self.levels.append([])
                items = sorted(self.levels[h])
                leftover = [items.pop()] if len(items) % 2 else []
                offset = self._rng.randint(0, 1)
                self.levels[h + 1].extend(items[offset::2])
                self.levels[h] = leftover
                if self.size() < self._max_size():
                    return

    def _weighted(self) -> list[tuple[float, int]]:
        pairs = [(x, 1 << h) for h, level in enumerate(self.levels) for x in level]
        pairs.sort()
        return pairs

    def rank(self, x: float) -> float:
        """Estimated fraction of added values that are <= x."""
        if self.n == 0:
            raise ValueError("empty sketch")
        pairs = self._weighted()
        total = sum(w for _, w in pairs)
        return sum(w for v, w in pairs if v <= x) / total

    def quantile(self, q: float) -> float:
        """Smallest retained value whose estimated rank reaches ``q``."""
        if not 0.0 <= q <= 1.0:
            raise ValueError("q must be within [0, 1]")
        if self.n == 0:
            raise ValueError("empty sketch")
        if q == 0.0:
            return self.min
        if q == 1.0:
            return self.max
        pairs = self._weighted()
        total = sum(w for _, w in pairs)
        target = q * total
        running = 0
        for v, w in pairs:
            running += w
            if running >= target:
                return v
        return self.max

    def merge(self, other: "KLL") -> None:
        if self.k != other.k:
            raise SketchMismatch("KLL sketches need the same k")
        while len(self.levels) < len(other.levels):
            self.levels.append([])
        for h, level in enumerate(other.levels):
            self.levels[h].extend(level)
        self.n += other.n
        self.min = min(self.min, other.min)
        self.max = max(self.max, other.max)
        while self.size() >= self._max_size():
            self._compress()

    def to_dict(self) -> dict:
        return {
            "k": self.k, "seed": self.seed, "n": self.n,
            "min": self.min if self.n else None, "max": self.max if self.n else None,
            "levels": self.levels,
        }

    @classmethod
    def from_dict(cls, state: dict) -> "KLL":
        sk = cls(state["k"], state["seed"])
        sk.n = state["n"]
        if sk.n:
            sk.min, sk.max = state["min"], state["max"]
        sk.levels = [list(map(float, level)) for level in state["levels"]] or [[]]
        sk._rng = _rng(sk.seed, sk.n)  # deterministic continuation after a reload
        return sk


def _rng(seed: int, n: int) -> random.Random:
    return random.Random(seed * 1_000_003 + n)
