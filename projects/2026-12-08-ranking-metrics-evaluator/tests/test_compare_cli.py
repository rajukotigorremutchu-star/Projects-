import json
import random
from pathlib import Path

import pytest

from rankeval.cli import main
from rankeval.compare import bootstrap_ci, compare_runs, randomization_p_value

DATA = Path(__file__).resolve().parent.parent / "data"


def test_exact_randomization_p_value():
    # 3 positive diffs: only all-plus and all-minus patterns reach |sum| -> 2/8
    p, exact = randomization_p_value([0.1, 0.2, 0.3], random.Random(0))
    assert exact and p == pytest.approx(0.25)


def test_identical_runs_have_p_value_one():
    p, exact = randomization_p_value([0.0] * 5, random.Random(0))
    assert exact and p == 1.0


def test_sampled_p_value_for_consistent_large_improvement():
    p, exact = randomization_p_value([0.1] * 30, random.Random(0), permutations=2000)
    assert not exact and p < 0.01


def test_bootstrap_ci_contains_mean_and_is_seeded():
    diffs = [0.3, -0.1, 0.2, 0.05, 0.4, 0.0]
    low, high = bootstrap_ci(diffs, random.Random(7))
    assert low <= sum(diffs) / len(diffs) <= high
    assert (low, high) == bootstrap_ci(diffs, random.Random(7))


def test_compare_runs_counts_and_direction():
    qrels = {"q1": {"a": 1}, "q2": {"b": 1}, "q3": {"c": 1}}
    run_a = {"q1": ["x", "a"], "q2": ["b"], "q3": ["c"]}
    run_b = {"q1": ["a"], "q2": ["b"], "q3": ["x", "c"]}
    c = compare_runs(qrels, run_a, run_b, metric="mrr", ks=(1,))
    assert (c.wins, c.ties, c.losses) == (1, 1, 1)
    assert c.mean_diff == pytest.approx(0.0)


def test_compare_unknown_metric():
    with pytest.raises(ValueError, match="unknown metric"):
        compare_runs({"q": {"a": 1}}, {}, {}, metric="ndcg@3", ks=(5,))


def test_cli_eval_json_on_sample_data(capsys):
    code = main(["eval", "--qrels", str(DATA / "qrels.tsv"), "--run", str(DATA / "run_rerank.tsv"), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 0
    assert report["queries_evaluated"] == 11
    assert report["skipped_no_relevant"] == ["q10"]
    assert report["missing_from_run"] == ["q12"]
    assert report["per_query"]["q12"]["ndcg@10"] == 0.0


def test_cli_compare_is_deterministic(capsys):
    args = [
        "compare",
        "--qrels", str(DATA / "qrels.tsv"),
        "--run-a", str(DATA / "run_bm25.tsv"),
        "--run-b", str(DATA / "run_rerank.tsv"),
        "--json",
    ]
    assert main(args) == 0
    first = json.loads(capsys.readouterr().out)
    assert main(args) == 0
    second = json.loads(capsys.readouterr().out)
    assert first == second
    assert first["queries"] == 11 and first["exact"] is True
    assert first["wins"] + first["ties"] + first["losses"] == 11


def test_cli_text_output_and_bad_input(tmp_path, capsys):
    assert main(["eval", "--qrels", str(DATA / "qrels.tsv"), "--run", str(DATA / "run_bm25.tsv")]) == 0
    out = capsys.readouterr().out
    assert "ndcg@10" in out and "q99" in out
    bad = tmp_path / "bad.tsv"
    bad.write_text("q1 d1\n")
    assert main(["eval", "--qrels", str(bad), "--run", str(DATA / "run_bm25.tsv")]) == 2
    assert "expected 3 fields" in capsys.readouterr().err
    assert main(["eval", "--qrels", str(DATA / "qrels.tsv"), "--run", str(bad), "--k", "0"]) == 2
