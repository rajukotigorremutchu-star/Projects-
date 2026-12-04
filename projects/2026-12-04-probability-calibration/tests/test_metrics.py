import math

import pytest

from calibkit.metrics import (
    brier_score,
    expected_calibration_error,
    log_loss,
    max_calibration_error,
    reliability_bins,
    summarize,
)


def test_brier_perfect_and_worst():
    assert brier_score([1.0, 0.0], [1, 0]) == 0.0
    assert brier_score([0.0, 1.0], [1, 0]) == 1.0


def test_log_loss_matches_hand_computation():
    expected = -(math.log(0.8) + math.log(0.6)) / 2
    assert log_loss([0.8, 0.4], [1, 0]) == pytest.approx(expected)


def test_log_loss_is_finite_at_extremes():
    assert math.isfinite(log_loss([0.0, 1.0], [1, 0]))


def test_perfectly_calibrated_bins_have_zero_ece():
    # 10 predictions at 0.3 with 3 positives, 10 at 0.7 with 7 positives
    probs = [0.3] * 10 + [0.7] * 10
    labels = [1] * 3 + [0] * 7 + [1] * 7 + [0] * 3
    assert expected_calibration_error(probs, labels) == pytest.approx(0.0)
    assert max_calibration_error(probs, labels) == pytest.approx(0.0)


def test_ece_is_count_weighted():
    # bin A: 3 preds at 0.9, all negative (gap 0.9); bin B: 1 pred at 0.1, negative (gap 0.1)
    probs = [0.9, 0.9, 0.9, 0.1]
    labels = [0, 0, 0, 0]
    assert expected_calibration_error(probs, labels) == pytest.approx((3 * 0.9 + 0.1) / 4)
    assert max_calibration_error(probs, labels) == pytest.approx(0.9)


def test_uniform_bins_skip_empty_and_put_one_in_last_bin():
    bins = reliability_bins([0.05, 1.0], [0, 1], n_bins=10)
    assert [b.count for b in bins] == [1, 1]
    assert bins[-1].lower == 0.9


def test_quantile_bins_have_equal_counts_and_keep_ties_together():
    probs = [i / 100 for i in range(100)]
    labels = [i % 2 for i in range(100)]
    assert [b.count for b in reliability_bins(probs, labels, 4, "quantile")] == [25] * 4
    tied = reliability_bins([0.5] * 6 + [0.9] * 2, [0] * 8, 4, "quantile")
    assert [b.count for b in tied] == [6, 2]


def test_signed_gap_marks_overconfidence():
    (b,) = reliability_bins([0.9] * 4, [1, 0, 0, 0], n_bins=10)
    assert b.gap == pytest.approx(0.65)


@pytest.mark.parametrize(
    "probs,labels",
    [([0.5], [1, 0]), ([], []), ([1.2], [1]), ([0.5], [2]), ([float("nan")], [0])],
)
def test_invalid_inputs_raise(probs, labels):
    with pytest.raises(ValueError):
        brier_score(probs, labels)


def test_unknown_strategy_raises():
    with pytest.raises(ValueError):
        reliability_bins([0.5], [1], strategy="kmeans")


def test_summarize_keys():
    s = summarize([0.2, 0.8], [0, 1])
    assert set(s) == {"n", "brier", "log_loss", "ece", "ece_quantile", "mce", "accuracy"}
    assert s["accuracy"] == 1.0
