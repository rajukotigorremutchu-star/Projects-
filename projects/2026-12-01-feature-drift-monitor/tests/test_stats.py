import math
import random

import pytest

from driftwatch import __version__
from driftwatch.stats import (bin_shares, categorical_psi, ks_pvalue, ks_statistic,
                              numeric_psi, psi_from_shares, quantile_edges)


def test_version():
    assert __version__ == "0.1.0"


def test_quantile_edges_equal_count_bins():
    edges = quantile_edges(list(range(100)), bins=4)
    assert edges == [25, 50, 75]
    assert bin_shares(range(100), edges) == [0.25, 0.25, 0.25, 0.25]


def test_quantile_edges_drop_ties():
    edges = quantile_edges([0] * 90 + list(range(1, 11)), bins=10)
    assert edges == sorted(set(edges))
    assert all(e > 0 for e in edges)


def test_bin_shares_outer_bins_are_open():
    assert bin_shares([-100, 5, 1000], [0, 10]) == pytest.approx([1 / 3, 1 / 3, 1 / 3])


def test_psi_zero_for_identical_shares():
    assert psi_from_shares([0.2, 0.3, 0.5], [0.2, 0.3, 0.5]) == 0


def test_psi_matches_hand_calculation():
    # (0.6-0.5)*ln(0.6/0.5) + (0.4-0.5)*ln(0.4/0.5), with tiny epsilon
    expected = 0.1 * math.log(1.2) - 0.1 * math.log(0.8)
    assert psi_from_shares([0.5, 0.5], [0.6, 0.4]) == pytest.approx(expected, rel=1e-3)


def test_psi_finite_when_bin_empty():
    assert math.isfinite(psi_from_shares([0.5, 0.5], [1.0, 0.0]))


def test_numeric_psi_detects_shift_not_noise():
    rng = random.Random(3)
    base = [rng.gauss(0, 1) for _ in range(2000)]
    same = [rng.gauss(0, 1) for _ in range(2000)]
    shifted = [rng.gauss(1, 1) for _ in range(2000)]
    assert numeric_psi(base, same) < 0.05
    assert numeric_psi(base, shifted) > 0.25


def test_categorical_psi_handles_new_category():
    assert categorical_psi(["a", "b"] * 50, ["a", "b"] * 50) == 0
    assert categorical_psi(["a", "b"] * 50, ["a", "b", "c"] * 50) > 0.25


def test_ks_statistic_known_values():
    assert ks_statistic([1, 2, 3], [1, 2, 3]) == 0
    assert ks_statistic([1, 2, 3], [4, 5, 6]) == 1
    assert ks_statistic([1, 2, 3, 4], [3, 4, 5, 6]) == pytest.approx(0.5)


def test_ks_statistic_handles_ties_across_samples():
    # Equal values on both sides must not create a spurious gap.
    assert ks_statistic([1, 1, 2, 2], [1, 2]) == 0


def test_ks_pvalue_behaviour():
    assert ks_pvalue(0, 100, 100) == 1.0
    assert ks_pvalue(0.05, 500, 500) > 0.5
    assert ks_pvalue(0.3, 500, 500) < 1e-10
    # Reference: Kolmogorov Q(1.36) ~= 0.049 (the classic 5% critical value).
    n = 10_000
    d = 1.36 / math.sqrt(n * n / (2 * n))
    assert ks_pvalue(d, n, n) == pytest.approx(0.049, abs=0.003)


@pytest.mark.parametrize("fn,args", [
    (quantile_edges, ([],)),
    (quantile_edges, ([1, 2], 1)),
    (ks_statistic, ([], [1])),
    (categorical_psi, ([], ["a"])),
])
def test_empty_or_invalid_inputs_raise(fn, args):
    with pytest.raises(ValueError):
        fn(*args)
