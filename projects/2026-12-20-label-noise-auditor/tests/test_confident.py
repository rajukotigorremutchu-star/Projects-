import pytest

from labelaudit.confident import audit, calibrate, confident_joint, per_class_thresholds

CLASSES = ["a", "b"]


def test_thresholds_are_mean_self_probability_per_class():
    labels = ["a", "a", "b"]
    probs = [[0.9, 0.1], [0.7, 0.3], [0.2, 0.8]]
    assert per_class_thresholds(CLASSES, labels, probs) == pytest.approx([0.8, 0.8])


def test_confident_joint_counts_off_diagonal_and_skips_unsure_rows():
    labels = ["a", "a", "b", "b"]
    probs = [[0.9, 0.1], [0.1, 0.9], [0.2, 0.8], [0.5, 0.5]]
    C, assign = confident_joint(CLASSES, labels, probs, [0.6, 0.6])
    assert C == [[1, 1], [0, 1]]
    assert assign == [0, 1, 1, None]


def test_calibrate_rescales_rows_to_label_counts():
    Q = calibrate([[2, 0], [1, 1]], [4, 6])
    assert [v for row in Q for v in row] == pytest.approx([0.4, 0.0, 0.3, 0.3])
    assert calibrate([[0, 0], [0, 0]], [1, 1]) == [[0.0, 0.0], [0.0, 0.0]]


def test_audit_flags_the_flipped_row_with_suggestion():
    labels = ["a"] * 5 + ["b"] * 5
    probs = [[0.95, 0.05]] * 5 + [[0.1, 0.9]] * 4 + [[0.97, 0.03]]
    r = audit(labels, CLASSES, probs)
    assert [(s.row, s.given, s.suggested) for s in r.issues] == [(9, "b", "a")]
    assert r.estimated_issues == 1
    assert r.noise_rate["b"] == pytest.approx(0.2)
    assert r.noise_rate["a"] == 0.0
    assert r.quality[9] == pytest.approx(0.03)


def test_audit_ranks_lowest_self_confidence_first_and_caps_at_estimate():
    labels = ["a"] * 6 + ["b"] * 6
    probs = [[0.9, 0.1]] * 4 + [[0.08, 0.92], [0.05, 0.95]] + [[0.1, 0.9]] * 6
    r = audit(labels, CLASSES, probs)
    assert [s.row for s in r.issues] == [5, 4]
    assert r.estimated_issues == 2


def test_clean_data_has_no_issues():
    labels = ["a", "b"] * 5
    probs = [[0.9, 0.1], [0.1, 0.9]] * 5
    r = audit(labels, CLASSES, probs)
    assert r.issues == [] and r.estimated_issues == 0


def test_audit_rejects_mismatched_input():
    with pytest.raises(ValueError):
        audit(["a"], CLASSES, [])
    with pytest.raises(ValueError):
        audit(["c"], CLASSES, [[0.5, 0.5]])
