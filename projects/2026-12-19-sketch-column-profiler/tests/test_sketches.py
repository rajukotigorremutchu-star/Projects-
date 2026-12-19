import bisect
import random

import pytest

from sketchprof.hashing import hash64
from sketchprof.sketches import KLL, CountMinTopK, HyperLogLog, SketchMismatch


def test_hash_is_stable_and_seeded():
    assert hash64("abc") == hash64("abc")
    assert hash64("abc") != hash64("abd")
    assert hash64("abc", seed=1) != hash64("abc", seed=0)
    assert 0 <= hash64("x") < 2**64


@pytest.mark.parametrize("n", [0, 1, 10, 500])
def test_hll_small_counts_are_near_exact(n):
    h = HyperLogLog(12)
    for i in range(n):
        h.add(f"v{i}")
        h.add(f"v{i}")  # duplicates do not change the estimate
    assert abs(h.estimate() - n) <= max(1, 0.02 * n)


@pytest.mark.parametrize("n", [20_000, 100_000])
def test_hll_large_counts_within_three_standard_errors(n):
    h = HyperLogLog(12)
    for i in range(n):
        h.add(str(i))
    assert abs(h.estimate() - n) / n < 3 * h.relative_error()


def test_hll_merge_equals_union():
    a, b, both = HyperLogLog(10), HyperLogLog(10), HyperLogLog(10)
    for i in range(3000):
        a.add(str(i))
        both.add(str(i))
    for i in range(2000, 6000):
        b.add(str(i))
        both.add(str(i))
    a.merge(b)
    assert a.registers == both.registers


def test_hll_rejects_bad_params_and_mismatched_merge():
    with pytest.raises(ValueError):
        HyperLogLog(3)
    with pytest.raises(SketchMismatch):
        HyperLogLog(10).merge(HyperLogLog(11))


def test_hll_roundtrip():
    h = HyperLogLog(8, seed=3)
    for i in range(100):
        h.add(str(i))
    again = HyperLogLog.from_dict(h.to_dict())
    assert again.estimate() == h.estimate()


def test_count_min_never_undercounts_and_finds_heavy_hitters():
    rng = random.Random(7)
    cms = CountMinTopK(width=256, depth=4, capacity=10)
    truth = {}
    for _ in range(20_000):
        v = str(int(rng.paretovariate(1.2)))
        truth[v] = truth.get(v, 0) + 1
        cms.add(v)
    for v, c in truth.items():
        est = cms.estimate(v)
        assert c <= est <= c + cms.error_bound()
    expected = sorted(truth, key=lambda v: -truth[v])[:3]
    assert [v for v, _ in cms.top(3)] == expected


def test_count_min_merge_matches_single_pass():
    a, b, both = CountMinTopK(64, 3, 5), CountMinTopK(64, 3, 5), CountMinTopK(64, 3, 5)
    for i in range(400):
        v = str(i % 17)
        (a if i % 2 else b).add(v)
        both.add(v)
    a.merge(b)
    assert a.table == both.table and a.total == both.total
    assert a.top(3) == both.top(3)
    with pytest.raises(SketchMismatch):
        a.merge(CountMinTopK(32, 3, 5))


def test_count_min_roundtrip():
    c = CountMinTopK(32, 2, 3)
    for v in "aabbbc":
        c.add(v)
    again = CountMinTopK.from_dict(c.to_dict())
    assert again.top(3) == c.top(3) == [("b", 3), ("a", 2), ("c", 1)]


def _max_rank_error(sk, values):
    s = sorted(values)
    worst = 0.0
    for i in range(1, 100):
        q = i / 100
        v = sk.quantile(q)
        lo, hi = bisect.bisect_left(s, v) / len(s), bisect.bisect_right(s, v) / len(s)
        worst = max(worst, 0.0 if lo <= q <= hi else min(abs(q - lo), abs(q - hi)))
    return worst


def test_kll_exact_while_small():
    k = KLL(k=50)
    for x in [5, 1, 4, 2, 3]:
        k.add(x)
    assert k.quantile(0.5) == 3
    assert k.quantile(0) == 1 and k.quantile(1) == 5
    assert k.rank(2) == pytest.approx(0.4)


def test_kll_rank_error_and_bounded_memory():
    rng = random.Random(11)
    xs = [rng.lognormvariate(3, 1) for _ in range(50_000)]
    k = KLL(k=200)
    for x in xs:
        k.add(x)
    assert k.size() < 3 * 200
    assert _max_rank_error(k, xs) < 0.02
    assert k.min == min(xs) and k.max == max(xs)


def test_kll_merge_of_partitions_keeps_accuracy():
    rng = random.Random(5)
    xs = [rng.gauss(0, 1) for _ in range(40_000)]
    parts = [KLL(k=200, seed=i) for i in range(4)]
    for i, x in enumerate(xs):
        parts[i % 4].add(x)
    total = parts[0]
    for p in parts[1:]:
        total.merge(p)
    assert total.n == len(xs)
    assert _max_rank_error(total, xs) < 0.02


def test_kll_is_deterministic_and_roundtrips():
    def build():
        k = KLL(k=32, seed=9)
        for i in range(5000):
            k.add((i * 7919) % 1000)
        return k

    a, b = build(), build()
    assert a.levels == b.levels
    again = KLL.from_dict(a.to_dict())
    assert again.quantile(0.9) == a.quantile(0.9)


def test_kll_rejects_nan_and_empty_queries():
    k = KLL()
    with pytest.raises(ValueError):
        k.quantile(0.5)
    with pytest.raises(ValueError):
        k.add(float("nan"))
