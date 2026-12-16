import math

import pytest

from threshtune.curve import sweep
from threshtune.select import (CostMatrix, best_fbeta, make_selector, max_recall_at_fpr,
                               max_recall_at_precision, min_cost)

SCORES = [0.9, 0.8, 0.8, 0.4, 0.2]
LABELS = [1, 1, 0, 1, 0]
PTS = sweep(SCORES, LABELS)


def test_min_cost_trades_fp_against_fn():
    # FN expensive: catch every positive at 0.4 (1 FP, 0 FN).
    assert min_cost(PTS, CostMatrix(fp=1, fn=5)).threshold == 0.4
    # FP expensive: only the top score, which is a true positive, is flagged.
    assert min_cost(PTS, CostMatrix(fp=10, fn=1)).threshold == 0.9
    # Every positive costs more to flag than to miss: flag nothing.
    assert min_cost(sweep([0.9, 0.1], [0, 1]), CostMatrix(fp=10, fn=1)).threshold == math.inf


def test_min_cost_ties_break_toward_higher_threshold():
    pts = sweep([0.7, 0.3], [1, 0])
    sel = min_cost(pts, CostMatrix(fp=1, fn=1))
    assert sel.threshold == 0.7 and sel.value == 0
    tie_pts = sweep([0.6, 0.5], [0, 1])  # thr 0.5 -> 1 FP; inf -> 1 FN; 0.6 -> 1 FP + 1 FN
    assert min_cost(tie_pts, CostMatrix(fp=1, fn=1)).threshold == math.inf


def test_bayes_threshold():
    assert CostMatrix(fp=1, fn=9).bayes_threshold() == pytest.approx(0.1)
    assert CostMatrix(fp=1, fn=1).bayes_threshold() == pytest.approx(0.5)
    assert CostMatrix(fp=0, fn=0).bayes_threshold() is None


def test_best_fbeta_prefers_recall_as_beta_grows():
    pts = sweep([0.9, 0.8, 0.7, 0.6, 0.5], [1, 1, 0, 0, 1])
    assert best_fbeta(pts, 0.5).threshold == 0.8  # precise: 2 TP, 0 FP
    assert best_fbeta(pts, 2.0).threshold == 0.5  # recall-heavy: all 3 TP, 2 FP
    with pytest.raises(ValueError):
        best_fbeta(pts, 0)


def test_precision_floor_and_infeasible():
    sel = max_recall_at_precision(PTS, 0.7)
    assert sel.threshold == 0.4 and sel.value == pytest.approx(1.0)
    assert max_recall_at_precision(PTS, 1.0).threshold == 0.9
    assert max_recall_at_precision(sweep([0.9, 0.1], [0, 1]), 0.6) is None


def test_fpr_cap():
    assert max_recall_at_fpr(PTS, 0.0).threshold == 0.9
    assert max_recall_at_fpr(PTS, 0.5).threshold == 0.4
    assert max_recall_at_fpr(PTS, 1.0).threshold == 0.4  # same recall, higher threshold wins


def test_make_selector_dispatch():
    assert make_selector("cost", fp_cost=1, fn_cost=5)(PTS).threshold == 0.4
    assert make_selector("fpr", max_fpr=0.0)(PTS).threshold == 0.9
    with pytest.raises(ValueError):
        make_selector("auc")
