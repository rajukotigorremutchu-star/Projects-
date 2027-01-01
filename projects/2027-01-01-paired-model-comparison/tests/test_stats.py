import random

import pytest

from modelduel.stats import delong, mcnemar


def brute_delong_var(labels, a, b):
    """O(m*n) DeLong variance of AUC(b) - AUC(a), straight from the definition."""
    def comps(s):
        pos = [x for x, y in zip(s, labels) if y]
        neg = [x for x, y in zip(s, labels) if not y]
        psi = lambda p, q: 1.0 if p > q else 0.5 if p == q else 0.0
        v10 = [sum(psi(p, q) for q in neg) / len(neg) for p in pos]
        v01 = [sum(psi(p, q) for p in pos) / len(pos) for q in neg]
        return v10, v01

    def cov(x, y):
        mx, my = sum(x) / len(x), sum(y) / len(y)
        return sum((i - mx) * (j - my) for i, j in zip(x, y)) / (len(x) - 1)

    a10, a01 = comps(a)
    b10, b01 = comps(b)
    m, n = len(a10), len(a01)
    d10 = [q - p for p, q in zip(a10, b10)]
    d01 = [q - p for p, q in zip(a01, b01)]
    return cov(d10, d10) / m + cov(d01, d01) / n


def test_mcnemar_exact_values():
    y = [1] * 10
    r = mcnemar(y, [0] * 10, [1] * 10)        # 0 vs 10 discordant
    assert (r.a_only, r.b_only) == (0, 10)
    assert r.p_exact == pytest.approx(2 * 0.5 ** 10)
    assert r.p_mid == pytest.approx(0.5 ** 10)
    # symmetric in the two models
    assert mcnemar(y, [1] * 10, [0] * 10).p_exact == pytest.approx(r.p_exact)


def test_mcnemar_balanced_and_empty():
    y = [1, 1, 0, 0]
    r = mcnemar(y, [1, 0, 0, 1], [0, 1, 1, 0])  # 2 vs 2
    assert r.p_exact == 1.0
    assert mcnemar(y, y, y).p_exact == 1.0 and mcnemar(y, y, y).discordant == 0


def test_delong_matches_brute_force():
    rng = random.Random(7)
    y = [int(rng.random() < 0.35) for _ in range(150)]
    a = [round(v + rng.gauss(0, 0.8), 1) for v in y]   # ties on purpose
    b = [v * 1.3 + rng.gauss(0, 0.8) for v in y]
    d = delong(y, a, b)
    assert d.se ** 2 == pytest.approx(brute_delong_var(y, a, b))
    assert d.ci_low < d.diff < d.ci_high


def test_delong_identical_models():
    y = [0, 1, 0, 1, 1, 0]
    s = [0.1, 0.8, 0.3, 0.6, 0.4, 0.5]
    d = delong(y, s, s)
    assert d.diff == 0 and d.se == 0 and d.p == 1.0


def test_delong_false_positive_rate_under_null():
    """Two exchangeable models: the 5% test should reject about 5% of the time."""
    rng = random.Random(11)
    rejections = 0
    trials = 300
    for _ in range(trials):
        y = [int(rng.random() < 0.3) for _ in range(200)]
        if not 0 < sum(y) < 200:
            continue
        base = [v + rng.gauss(0, 1) for v in y]
        a = [x + rng.gauss(0, 0.7) for x in base]
        b = [x + rng.gauss(0, 0.7) for x in base]
        rejections += delong(y, a, b).p < 0.05
    assert 0.015 <= rejections / trials <= 0.09
