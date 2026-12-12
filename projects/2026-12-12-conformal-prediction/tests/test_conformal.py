import math
import random

import pytest

from conformkit.conformal import (
    APSClassifier,
    AbsoluteResidualRegressor,
    LACClassifier,
    NormalizedResidualRegressor,
    RandomizedAPSClassifier,
    conformal_quantile,
    min_calibration_size,
)


def test_quantile_uses_finite_sample_rank():
    scores = list(range(1, 11))  # n = 10
    # ceil(11 * 0.9) = 10 -> 10th smallest
    assert conformal_quantile(scores, 0.1) == 10
    # ceil(11 * 0.8) = 9
    assert conformal_quantile(scores, 0.2) == 9
    # order of input does not matter
    assert conformal_quantile(list(reversed(scores)), 0.2) == 9


def test_quantile_is_infinite_when_too_few_rows():
    assert conformal_quantile([1.0, 2.0, 3.0], 0.1) == math.inf


@pytest.mark.parametrize("alpha", [0.01, 0.05, 0.1, 0.2, 0.25, 0.3, 0.5])
def test_min_calibration_size_matches_quantile(alpha):
    n = min_calibration_size(alpha)
    assert conformal_quantile([0.0] * n, alpha) != math.inf
    if n > 1:
        assert conformal_quantile([0.0] * (n - 1), alpha) == math.inf


@pytest.mark.parametrize("bad", [0, 1, -0.1, 1.5])
def test_alpha_validation(bad):
    with pytest.raises(ValueError):
        conformal_quantile([1.0], bad)


def test_quantile_rejects_empty_and_nan():
    with pytest.raises(ValueError):
        conformal_quantile([], 0.1)
    with pytest.raises(ValueError):
        conformal_quantile([1.0, float("nan")], 0.5)


def test_absolute_regressor_interval():
    m = AbsoluteResidualRegressor(0.1).fit(list(range(1, 11)), [0.0] * 10)
    assert m.qhat == 10
    assert m.predict([5.0]) == [(-5.0, 15.0)]


def test_normalized_regressor_scales_by_sigma():
    m = NormalizedResidualRegressor(0.5).fit([2.0, 4.0, 6.0], [0.0, 0.0, 0.0], [1.0, 2.0, 3.0])
    assert m.qhat == 2.0  # all scores are 2
    assert m.predict([10.0, 10.0], [1.0, 3.0]) == [(8.0, 12.0), (4.0, 16.0)]
    with pytest.raises(ValueError):
        m.predict([1.0], [-1.0])


def test_unfitted_raises():
    with pytest.raises(RuntimeError):
        AbsoluteResidualRegressor().predict([1.0])


def _gaussian_rows(rng, n):
    preds = [rng.uniform(0, 10) for _ in range(n)]
    return [p + rng.gauss(0, 1) for p in preds], preds


def test_regression_marginal_coverage_on_exchangeable_data():
    rng = random.Random(7)
    covs = []
    for _ in range(40):
        y_cal, p_cal = _gaussian_rows(rng, 200)
        y_te, p_te = _gaussian_rows(rng, 200)
        m = AbsoluteResidualRegressor(0.1).fit(y_cal, p_cal)
        ivs = m.predict(p_te)
        covs.append(sum(lo <= y <= hi for y, (lo, hi) in zip(y_te, ivs)) / 200)
    avg = sum(covs) / len(covs)
    # Theory: expected coverage in [0.9, 0.9 + 1/(n+1)]; allow Monte Carlo noise.
    assert 0.885 <= avg <= 0.92


PROBS = {"a": 0.6, "b": 0.3, "c": 0.1}


def test_lac_score_and_set():
    assert LACClassifier.score(PROBS, "b") == pytest.approx(0.7)
    m = LACClassifier(0.5)
    m.qhat = 0.75
    assert m.predict_set(PROBS) == ["a", "b"]
    m.qhat = 0.3
    assert m.predict_set({"a": 0.5, "b": 0.5}) == []  # LAC can return empty sets


def test_aps_score_is_cumulative_mass():
    assert APSClassifier.score(PROBS, "a") == pytest.approx(0.6)
    assert APSClassifier.score(PROBS, "b") == pytest.approx(0.9)
    assert APSClassifier.score(PROBS, "c") == pytest.approx(1.0)
    with pytest.raises(KeyError):
        APSClassifier.score(PROBS, "z")


def test_aps_set_is_never_empty_and_stops_at_qhat():
    m = APSClassifier(0.1)
    m.qhat = 0.85
    assert m.predict_set(PROBS) == ["a", "b"]
    m.qhat = 0.01
    assert m.predict_set(PROBS) == ["a"]


def test_ties_are_broken_by_label():
    m = APSClassifier(0.1)
    m.qhat = 0.5
    assert m.predict_set({"b": 0.5, "a": 0.5}) == ["a"]


def test_randomized_aps_score_and_set():
    assert RandomizedAPSClassifier.score(PROBS, "b", 0.5) == pytest.approx(0.6 + 0.15)
    m = RandomizedAPSClassifier(0.1)
    # scores with u=0.5: a=0.30, b=0.75, c=0.95
    m.qhat = 0.7
    assert m.predict_set(PROBS, u=0.5) == ["a"]
    m.qhat = 0.8
    assert m.predict_set(PROBS, u=0.5) == ["a", "b"]
    m.qhat = 0.2
    assert m.predict_set(PROBS, u=0.5) == []  # randomized sets can be empty


def _class_rows(rng, n):
    probs, labels = [], []
    for _ in range(n):
        w = [rng.random() for _ in range(3)]
        p = {k: v / sum(w) for k, v in zip("abc", w)}
        probs.append(p)
        labels.append(rng.choices("abc", weights=[p["a"], p["b"], p["c"]])[0])
    return probs, labels


@pytest.mark.parametrize("cls", [LACClassifier, APSClassifier, RandomizedAPSClassifier])
def test_classifier_marginal_coverage(cls):
    rng = random.Random(11)
    covs = []
    for _ in range(30):
        cal_p, cal_y = _class_rows(rng, 200)
        te_p, te_y = _class_rows(rng, 200)
        m = cls(0.1).fit(cal_p, cal_y)
        sets = m.predict(te_p)
        covs.append(sum(y in s for y, s in zip(te_y, sets)) / 200)
    assert sum(covs) / len(covs) >= 0.885


def test_randomized_aps_is_reproducible_with_seed():
    rng = random.Random(3)
    cal_p, cal_y = _class_rows(rng, 100)
    te_p, _ = _class_rows(rng, 50)
    a = RandomizedAPSClassifier(0.2, seed=5).fit(cal_p, cal_y).predict(te_p)
    b = RandomizedAPSClassifier(0.2, seed=5).fit(cal_p, cal_y).predict(te_p)
    assert a == b
