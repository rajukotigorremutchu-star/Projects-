import random

import pytest

from threshtune.select import make_selector
from threshtune.stability import bootstrap, evaluate, group_report, percentile


def _data(n=400, seed=1):
    rng = random.Random(seed)
    scores = [rng.random() for _ in range(n)]
    labels = [int(rng.random() < s) for s in scores]  # calibrated by construction
    return scores, labels


def test_percentile_interpolates():
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == pytest.approx(2.5)
    assert percentile([5.0], 0.9) == 5.0
    with pytest.raises(ValueError):
        percentile([], 0.5)


def test_bootstrap_is_seeded_and_brackets_bayes_cutoff():
    scores, labels = _data()
    sel = make_selector("cost", fp_cost=1, fn_cost=3)  # Bayes cut-off 0.25
    a = bootstrap(scores, labels, sel, resamples=150, seed=7)
    b = bootstrap(scores, labels, sel, resamples=150, seed=7)
    assert a.as_dict() == b.as_dict()
    assert a.threshold_low <= 0.25 <= a.threshold_high
    assert a.threshold_low <= a.threshold_median <= a.threshold_high
    assert a.infeasible == 0 and len(a.thresholds) == 150


def test_bootstrap_counts_infeasible_resamples():
    scores, labels = _data(60)
    res = bootstrap(scores, labels, make_selector("precision", min_precision=1.01), resamples=20)
    assert res.infeasible == 20 and res.threshold_low is None


def test_bootstrap_argument_checks():
    scores, labels = _data(20)
    with pytest.raises(ValueError):
        bootstrap(scores, labels, make_selector("fbeta"), resamples=0)
    with pytest.raises(ValueError):
        bootstrap(scores, labels, make_selector("fbeta"), confidence=1.0)


def test_group_report_splits_counts():
    scores = [0.9, 0.2, 0.8, 0.1]
    labels = [1, 1, 0, 0]
    rep = group_report(scores, labels, ["a", "a", "b", "b"], 0.5)
    assert list(rep) == ["a", "b"]
    assert (rep["a"].tp, rep["a"].fn) == (1, 1)
    assert (rep["b"].fp, rep["b"].tn) == (1, 1)
    with pytest.raises(ValueError):
        group_report(scores, labels, ["a"], 0.5)


def test_evaluate_applies_fixed_threshold():
    p = evaluate([0.9, 0.5, 0.4], [1, 0, 1], 0.5)
    assert (p.tp, p.fp, p.tn, p.fn) == (1, 1, 0, 1)
