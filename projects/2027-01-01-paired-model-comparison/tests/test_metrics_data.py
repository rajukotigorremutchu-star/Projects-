import itertools
import random

import pytest

from modelduel.data import DataError, load_paired
from modelduel.metrics import auc, confusion, from_confusion, midranks, predict


def brute_auc(labels, scores):
    pos = [s for y, s in zip(labels, scores) if y]
    neg = [s for y, s in zip(labels, scores) if not y]
    total = sum(1.0 if p > n else 0.5 if p == n else 0.0 for p, n in itertools.product(pos, neg))
    return total / (len(pos) * len(neg))


def test_midranks_average_ties():
    assert midranks([3, 1, 3, 2]) == [3.5, 1.0, 3.5, 2.0]


def test_auc_matches_pairwise_count_with_ties():
    rng = random.Random(4)
    for _ in range(20):
        y = [rng.randint(0, 1) for _ in range(60)]
        y[0], y[1] = 0, 1
        s = [round(rng.random(), 1) for _ in range(60)]  # heavy ties
        assert auc(y, s) == pytest.approx(brute_auc(y, s))


def test_confusion_and_ratios():
    y = [1, 1, 0, 0, 1]
    p = predict([0.9, 0.2, 0.6, 0.1, 0.5], 0.5)
    assert p == [1, 0, 1, 0, 1]
    assert confusion(y, p) == (2, 1, 1, 1)
    m = from_confusion(2, 1, 1, 1)
    assert m["accuracy"] == pytest.approx(0.6)
    assert m["f1"] == pytest.approx(2 / 3)
    assert from_confusion(0, 0, 3, 2)["precision"] == 0.0


def test_load_paired_ok(sample_csv):
    d = load_paired(sample_csv, "label", "model_v1", "model_v2")
    assert len(d) == 3000 and 0 < d.positives < 3000


def test_load_errors_name_line(write_csv):
    path = write_csv("label,a,b\n1,0.2,0.3\n0,abc,0.1\n")
    with pytest.raises(DataError, match=r"in.csv:3: a is not a number"):
        load_paired(path, "label", "a", "b")
    path = write_csv("label,a,b\n2,0.2,0.3\n", "bad_label.csv")
    with pytest.raises(DataError, match=r":2: label must be 0/1"):
        load_paired(path, "label", "a", "b")
    path = write_csv("label,a,b\n1,0.2,\n0,0.1,0.2\n", "blank.csv")
    with pytest.raises(DataError, match=r":2: b is not a number"):
        load_paired(path, "label", "a", "b")


def test_load_rejects_missing_column_and_one_class(write_csv):
    path = write_csv("label,a\n1,0.2\n")
    with pytest.raises(DataError, match="missing column"):
        load_paired(path, "label", "a", "b")
    path = write_csv("label,a,b\n1,0.2,0.3\n1,0.4,0.5\n", "one.csv")
    with pytest.raises(DataError, match="both classes"):
        load_paired(path, "label", "a", "b")
