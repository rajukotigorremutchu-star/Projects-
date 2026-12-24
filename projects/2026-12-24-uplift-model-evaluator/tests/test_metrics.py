import pytest

from upliftkit.metrics import (
    Curve, auuc, normalized_qini, perfect_scores, policy_gain, qini_coefficient,
    qini_curve, uplift_by_bin, uplift_curve,
)

T = [1, 1, 0, 0, 1, 0]
Y = [1, 0, 0, 1, 1, 0]


def test_qini_curve_hand_computed():
    # Order by score: idx4 (T,Y=1), idx5 (C,0), idx0 (T,1), idx1 (T,0), idx2 (C,0), idx3 (C,1)
    c = qini_curve([3, 2, 1, 0, 5, 4], T, Y)
    assert c.values == [0.0, 0.0, 1.0, 2.0, 2.0, 2.0, 1.0]
    assert c.fractions[-1] == 1.0


def test_uplift_curve_hand_computed():
    c = uplift_curve([3, 2, 1, 0, 5, 4], T, Y)
    # k=2: 1/1 - 0/1 = 1 -> 2 ; k=6: 2/3 - 1/3 -> 2
    assert c.values[2] == pytest.approx(2.0)
    assert c.values[-1] == pytest.approx(2.0)


def test_constant_scores_are_exactly_random():
    assert qini_coefficient([0.0] * 6, T, Y) == pytest.approx(0.0)
    assert normalized_qini([0.0] * 6, T, Y) == pytest.approx(0.0)
    assert qini_curve([0.0] * 6, T, Y).fractions == [0.0, 1.0]


def test_oracle_is_one_and_reversed_oracle_is_negative():
    p = perfect_scores(T, Y)
    assert normalized_qini(p, T, Y) == pytest.approx(1.0)
    assert normalized_qini([-s for s in p], T, Y) < 0


def test_ties_do_not_depend_on_row_order():
    scores = [1, 1, 0, 0, 1, 0]
    perm = [5, 3, 1, 0, 4, 2]
    a = qini_coefficient(scores, T, Y)
    b = qini_coefficient([scores[i] for i in perm], [T[i] for i in perm], [Y[i] for i in perm])
    assert a == pytest.approx(b)


def test_curve_interpolation_and_area():
    c = Curve([0.0, 0.5, 1.0], [0.0, 2.0, 2.0])
    assert c.value_at(0.25) == pytest.approx(1.0)
    assert c.area() == pytest.approx(1.5)
    with pytest.raises(ValueError):
        c.value_at(1.5)


def test_bins_cover_all_rows_and_mark_empty_arms():
    bins = uplift_by_bin([6, 5, 4, 3, 2, 1], [1, 1, 0, 0, 1, 0], [1, 0, 0, 1, 1, 0], bins=3)
    assert [b.n for b in bins] == [2, 2, 2]
    assert bins[0].control == 0 and bins[0].observed_uplift is None
    assert bins[2].observed_uplift == pytest.approx(1.0)


def test_policy_gain_reports_share_of_total():
    g = policy_gain(perfect_scores(T, Y), T, Y, 1.0)
    assert g["incremental_top"] == pytest.approx(g["incremental_all"])
    assert g["share_of_all_gain"] == pytest.approx(1.0)


def test_length_mismatch_is_rejected():
    with pytest.raises(ValueError):
        auuc([1, 2], [1], [0])
