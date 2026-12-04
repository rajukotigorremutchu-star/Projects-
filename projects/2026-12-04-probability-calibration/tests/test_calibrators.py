import math
import random

import pytest

from calibkit.calibrators import HistogramBinning, Identity, IsotonicCalibrator, PlattScaler, make
from calibkit.metrics import expected_calibration_error


def _overconfident(n, seed):
    rng = random.Random(seed)
    scores, labels = [], []
    for _ in range(n):
        z = rng.gauss(0, 2.5)
        scores.append(1 / (1 + math.exp(-z)))
        labels.append(int(rng.random() < 1 / (1 + math.exp(-0.4 * z))))
    return scores, labels


def test_platt_recovers_known_slope():
    # true model: p = sigmoid(0.4 * logit(score))
    scores, labels = _overconfident(4000, seed=1)
    cal = PlattScaler().fit(scores, labels)
    assert cal.a == pytest.approx(0.4, abs=0.06)
    assert cal.b == pytest.approx(0.0, abs=0.1)


def test_platt_survives_separable_data():
    cal = PlattScaler().fit([0.1, 0.2, 0.8, 0.9], [0, 0, 1, 1])
    p = cal.predict([0.05, 0.95])
    assert all(math.isfinite(x) for x in p)
    assert 0 < p[0] < 0.5 < p[1] < 1


def test_isotonic_output_is_monotone_and_within_label_range():
    scores, labels = _overconfident(500, seed=2)
    cal = IsotonicCalibrator().fit(scores, labels)
    grid = [i / 100 for i in range(101)]
    preds = cal.predict(grid)
    assert all(a <= b + 1e-12 for a, b in zip(preds, preds[1:]))
    assert all(0.0 <= p <= 1.0 for p in preds)


def test_isotonic_pools_violators():
    cal = IsotonicCalibrator().fit([0.1, 0.2, 0.3], [1, 0, 1])
    # 0.1 -> 1 and 0.2 -> 0 violate order and are pooled to 0.5
    assert cal.ys == [0.5, 1.0]
    assert cal.predict([0.0, 1.0]) == [0.5, 1.0]


def test_isotonic_merges_tied_scores():
    cal = IsotonicCalibrator().fit([0.5, 0.5, 0.5, 0.5], [1, 1, 0, 0])
    assert cal.predict([0.5]) == [0.5]


def test_histogram_uses_smoothed_bin_rates():
    cal = HistogramBinning(n_bins=2).fit([0.1, 0.2, 0.7, 0.9], [0, 0, 1, 1])
    assert cal.predict([0.3, 0.6]) == [pytest.approx(1 / 4), pytest.approx(3 / 4)]
    assert cal.predict([0.99])[0] == pytest.approx(3 / 4)


def test_identity_clips():
    assert Identity().fit([0.5], [1]).predict([-0.1, 0.4, 1.3]) == [0.0, 0.4, 1.0]


@pytest.mark.parametrize("name", ["platt", "isotonic", "histogram"])
def test_calibration_reduces_ece_on_held_out_data(name):
    fit_s, fit_y = _overconfident(1500, seed=3)
    test_s, test_y = _overconfident(1500, seed=4)
    before = expected_calibration_error(test_s, test_y)
    after = expected_calibration_error(make(name).fit(fit_s, fit_y).predict(test_s), test_y)
    assert after < before / 2


def test_predict_before_fit_raises():
    with pytest.raises(RuntimeError):
        PlattScaler().predict([0.5])


def test_fit_validates_inputs():
    with pytest.raises(ValueError):
        IsotonicCalibrator().fit([0.1, 0.2], [0])
    with pytest.raises(ValueError):
        HistogramBinning().fit([0.1], [3])
    with pytest.raises(ValueError):
        make("beta")
