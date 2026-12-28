import itertools
import math

import pytest

from permimp.data import DataError, check_same_features, load_csv
from permimp.metrics import accuracy, get_metric, log_loss, roc_auc
from permimp.model import LogisticRegression


def brute_auc(y, s):
    pairs = [(i, j) for i, j in itertools.product(range(len(y)), repeat=2) if y[i] == 1 and y[j] == 0]
    return sum(1.0 if s[i] > s[j] else 0.5 if s[i] == s[j] else 0.0 for i, j in pairs) / len(pairs)


def test_auc_matches_pairwise_count_with_ties():
    y = [0, 1, 1, 0, 1, 0, 0, 1]
    s = [0.2, 0.2, 0.9, 0.5, 0.5, 0.1, 0.9, 0.3]
    assert roc_auc(y, s) == pytest.approx(brute_auc(y, s))
    assert roc_auc(y, [0.5] * 8) == 0.5


def test_auc_needs_both_classes():
    with pytest.raises(ValueError):
        roc_auc([1, 1], [0.1, 0.2])


def test_accuracy_and_log_loss():
    assert accuracy([0, 1, 1], [0.4, 0.5, 0.2]) == pytest.approx(2 / 3)
    assert log_loss([1, 0], [0.5, 0.5]) == pytest.approx(math.log(2))


def test_chance_and_lift_directions():
    y = [0, 0, 0, 1]
    assert get_metric("accuracy").chance(y) == 0.75
    ll = get_metric("log_loss")
    assert ll.chance(y) == pytest.approx(-(0.25 * math.log(0.25) + 0.75 * math.log(0.75)))
    assert ll.lift(0.2, y) == pytest.approx(ll.chance(y) - 0.2)
    assert ll.drop(0.2, 0.3) == pytest.approx(0.1)  # higher loss after shuffling = helped
    assert get_metric("auc").drop(0.9, 0.7) == pytest.approx(0.2)
    with pytest.raises(ValueError):
        get_metric("f1")


def test_model_is_deterministic_and_learns(toy):
    m1 = LogisticRegression().fit(toy.X, toy.y)
    m2 = LogisticRegression().fit(toy.X, toy.y)
    assert m1.w == m2.w
    assert roc_auc(toy.y, m1.predict_proba(toy.X)) > 0.9


def test_load_sample_and_drop(data_dir):
    ds = load_csv(str(data_dir / "test.csv"), "churned", ["refund_issued"])
    assert len(ds) == 1500 and "refund_issued" not in ds.features and "churned" not in ds.features
    check_same_features(ds, load_csv(str(data_dir / "train.csv"), "churned", ["refund_issued"]))


@pytest.mark.parametrize("body,msg", [
    ("a,y\n1,2\n", "line 2"),
    ("a,y\nx,1\n", "not a number"),
    ("a,y\n1,1\n2,1\n", "only one class"),
    ("a,z\n1,1\n", "label column"),
])
def test_load_errors(tmp_path, body, msg):
    p = tmp_path / "bad.csv"
    p.write_text(body)
    with pytest.raises(DataError, match=msg.replace("line 2", r"bad.csv:2")):
        load_csv(str(p), "y")
