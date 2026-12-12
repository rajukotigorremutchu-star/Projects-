import pytest

from conformkit.diagnostics import (
    binomial_band,
    group_report,
    interval_coverage,
    mean_width,
    set_coverage,
    set_size_histogram,
    summarize_intervals,
    summarize_sets,
)


def test_interval_coverage_and_width():
    ivs = [(0, 2), (0, 1), (2, 4)]
    assert interval_coverage([1, 2, 3], ivs) == pytest.approx(2 / 3)
    assert interval_coverage([0, 1, 4], ivs) == 1.0  # bounds are inclusive
    assert mean_width(ivs) == pytest.approx(5 / 3)
    with pytest.raises(ValueError):
        interval_coverage([1], ivs)


def test_set_coverage_and_histogram():
    sets = [["a"], ["a", "b"], []]
    assert set_coverage(["a", "b", "c"], sets) == pytest.approx(2 / 3)
    assert set_size_histogram(sets) == {0: 1, 1: 1, 2: 1}


def test_binomial_band():
    lo, hi = binomial_band(100, 0.9)
    assert lo == pytest.approx(0.9 - 1.96 * 0.03)
    assert hi == pytest.approx(0.9 + 1.96 * 0.03)
    with pytest.raises(ValueError):
        binomial_band(0, 0.9)


def test_group_report_flags():
    hits = [True] * 100 + [True] * 60 + [False] * 40 + [True] * 5
    sizes = [1.0] * 205
    groups = ["over"] * 100 + ["under"] * 100 + ["tiny"] * 5
    rows = {r["group"]: r for r in group_report(hits, sizes, groups, 0.9)}
    assert rows["over"]["status"] == "over"
    assert rows["under"]["status"] == "under"
    assert rows["under"]["coverage"] == 0.6
    assert rows["tiny"]["status"] == "few_rows"


def test_group_report_ok():
    hits = [True] * 90 + [False] * 10
    rows = group_report(hits, [2.0] * 100, ["g"] * 100, 0.9)
    assert rows == [{"group": "g", "n": 100, "coverage": 0.9, "mean_size": 2.0, "status": "ok"}]


def test_summaries():
    s = summarize_intervals([1, 5], [(0, 2), (0, 2)], 0.1, groups=["x", "y"])
    assert s["coverage"] == 0.5 and s["target"] == 0.9 and len(s["groups"]) == 2
    c = summarize_sets(["a", "b"], [["a"], []], 0.1)
    assert c["empty_sets"] == 1 and c["mean_set_size"] == 0.5
