import math
import random

import pytest

from threshtune.curve import confusion_at, sweep

SCORES = [0.9, 0.8, 0.8, 0.4, 0.2]
LABELS = [1, 1, 0, 1, 0]


def test_sweep_has_one_point_per_distinct_score_plus_inf():
    pts = sweep(SCORES, LABELS)
    assert [p.threshold for p in pts] == [math.inf, 0.9, 0.8, 0.4, 0.2]
    assert (pts[0].tp, pts[0].fp, pts[0].tn, pts[0].fn) == (0, 0, 2, 3)
    assert (pts[-1].tp, pts[-1].fp, pts[-1].tn, pts[-1].fn) == (3, 2, 0, 0)


def test_tied_scores_move_together():
    pts = sweep(SCORES, LABELS)
    at_08 = pts[2]
    assert (at_08.tp, at_08.fp) == (2, 1)


def test_sweep_matches_brute_force_on_random_data():
    rng = random.Random(3)
    scores = [round(rng.random(), 2) for _ in range(200)]
    labels = [int(rng.random() < 0.3) for _ in range(200)]
    for p in sweep(scores, labels):
        assert p == confusion_at(scores, labels, p.threshold)


def test_metrics_and_edge_definitions():
    p = sweep(SCORES, LABELS)[2]
    assert p.precision == pytest.approx(2 / 3)
    assert p.recall == pytest.approx(2 / 3)
    assert p.fpr == pytest.approx(0.5)
    assert p.f_beta(1.0) == pytest.approx(2 / 3)
    assert p.f_beta(2.0) == pytest.approx(5 * 2 / (5 * 2 + 4 * 1 + 1))
    none = sweep(SCORES, LABELS)[0]
    assert none.precision == 1.0 and none.recall == 0.0 and none.f_beta() == 0.0


@pytest.mark.parametrize("scores,labels", [
    ([0.1, 0.2], [1]),
    ([], []),
    ([0.1], [2]),
    ([float("nan")], [1]),
    ([float("inf")], [0]),
])
def test_invalid_input_rejected(scores, labels):
    with pytest.raises(ValueError):
        sweep(scores, labels)
