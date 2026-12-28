import json
import random

import pytest

from permimp.cli import main
from permimp.data import Dataset
from permimp.importance import (Importance, _flag_masked, audit, correlated_groups, percentile,
                                permutation_importance, permute_columns)
from permimp.metrics import get_metric
from permimp.model import LogisticRegression

AUC = get_metric("auc")


def test_percentile_interpolates():
    assert percentile([0, 10], 0.5) == 5
    assert percentile([3], 0.05) == 3


def test_permute_keeps_group_rows_together_and_values(toy):
    out = permute_columns(toy.X, [0, 1], random.Random(1))
    assert sorted(r[0] for r in out) == sorted(r[0] for r in toy.X)
    pairs = {(r[0], r[1]) for r in toy.X}
    assert all((r[0], r[1]) in pairs for r in out)
    assert [r[2] for r in out] == [r[2] for r in toy.X]  # untouched column


def test_correlated_groups(toy):
    assert correlated_groups(toy, 0.9) == [("a", "b")]
    assert correlated_groups(toy, 0.9999) == []


def test_noise_column_has_no_effect_and_signal_helps(toy):
    m = LogisticRegression().fit(toy.X, toy.y)
    rep = audit(m.predict_proba, toy, AUC, repeats=20, group_threshold=0.9)
    by = {i.name: i for i in rep["importances"]}
    assert by["c"].verdict == "no effect"
    assert by["a+b"].verdict == "helps"
    assert by["a+b"].mean >= max(by["a"].mean, by["b"].mean)
    assert rep["groups"] == ["a+b"]


def test_ignored_column_scores_exactly_zero(toy):
    predict = lambda X: [r[0] for r in X]  # uses only column a
    _, res = permutation_importance(predict, toy, AUC, [("c",), ("a",)], repeats=5)
    assert res[0].drops == [0.0] * 5 and res[0].verdict == "no effect"
    assert res[1].verdict == "helps" and "dominant" in res[1].flags


def test_results_do_not_depend_on_evaluation_order(toy):
    predict = lambda X: [r[0] + r[2] for r in X]
    _, r1 = permutation_importance(predict, toy, AUC, [("a",), ("c",)], repeats=5, seed=3)
    _, r2 = permutation_importance(predict, toy, AUC, [("c",), ("a",)], repeats=5, seed=3)
    assert r1[0].drops == r2[1].drops


def test_group_drop_exceeds_singles_for_redundant_copies():
    # b is an exact copy of a and the score is max(a, b): shuffling one copy
    # leaves most of the signal in the other, shuffling both removes it.
    rng = random.Random(0)
    X, y = [], []
    for _ in range(200):
        a = rng.gauss(0, 1)
        X.append([a, a])
        y.append(int(a > 0))
    ds = Dataset(["a", "b"], X, y)
    predict = lambda X: [max(r[0], r[1]) for r in X]
    _, res = permutation_importance(predict, ds, AUC, [("a",), ("b",), ("a", "b")], repeats=10)
    by = {r.name: r for r in res}
    assert by["a+b"].verdict == "helps"
    assert by["a+b"].mean > 2 * max(by["a"].mean, by["b"].mean)


def test_masked_flag_set_by_rule():
    lift = 0.4
    singles = [Importance("a", ("a",), [0.0, 0.0005], lift, 0.5), Importance("b", ("b",), [0.0, 0.0], lift, 0.5)]
    group = Importance("a+b", ("a", "b"), [0.1, 0.12], lift, 0.5)
    _flag_masked(singles + [group])
    assert group.flags == ["masked"]


def test_tolerance_and_hurts():
    assert Importance("x", ("x",), [-0.01, -0.02], 0.4, 0.5).verdict == "hurts"
    assert Importance("x", ("x",), [0.0008, 0.0009], 0.4, 0.5).verdict == "no effect"
    assert Importance("x", ("x",), [0.0008, 0.0009], 0.4, 0.5, tolerance=0.0).verdict == "helps"


def test_repeats_must_allow_spread(toy):
    with pytest.raises(ValueError):
        permutation_importance(lambda X: [0.5] * len(X), toy, AUC, [("a",)], repeats=1)


def _args(data_dir, *extra):
    return ["run", "--train", str(data_dir / "train.csv"), "--test", str(data_dir / "test.csv"),
            "--label", "churned", "--repeats", "10", *extra]


def test_cli_flags_the_leak_and_passes_without_it(data_dir, capsys):
    assert main(_args(data_dir, "--fail-on-dominant", "--json")) == 1
    rep = json.loads(capsys.readouterr().out)
    assert rep["dominant"] == ["refund_issued"]
    assert rep["importances"][0]["name"] == "refund_issued"
    assert "tenure_months+total_charges" in rep["groups"]

    assert main(_args(data_dir, "--fail-on-dominant", "--drop", "refund_issued", "--json")) == 0
    rep = json.loads(capsys.readouterr().out)
    by = {i["name"]: i for i in rep["importances"]}
    assert by["survey_score"]["verdict"] == "no effect"
    assert by["tenure_months"]["verdict"] == "helps"
    assert rep["baseline"] > 0.75


def test_cli_text_report_and_errors(data_dir, capsys):
    assert main(_args(data_dir, "--metric", "log_loss")) == 0
    out = capsys.readouterr().out
    assert "possible leakage: refund_issued" in out and "baseline" in out
    assert main(_args(data_dir, "--group", "tenure_months,nope")) == 2
    assert "unknown columns" in capsys.readouterr().err
    assert main(_args(data_dir, "--drop", "nope")) == 2
