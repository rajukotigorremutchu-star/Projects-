import csv
import json
from pathlib import Path

from dedupkit.cli import main
from dedupkit.matcher import MatchResult
from dedupkit.report import evaluate, golden_record

DATA = Path(__file__).resolve().parent.parent / "data" / "customers.csv"


def test_golden_record_survivorship():
    members = [
        {"id": "2", "name": "Bob", "city": "Rome"},
        {"id": "1", "name": "Robert", "city": ""},
        {"id": "3", "name": "Bob", "city": "Roma"},
    ]
    merged = golden_record(members, ["id", "name", "city"])
    assert merged["name"] == "Bob"  # most frequent
    assert merged["city"] == "Rome"  # tie on count and length -> record with smallest id
    assert merged["source_ids"] == "1;2;3"


def test_golden_record_tie_prefers_longer_then_smallest_id():
    members = [{"id": "b", "x": "ab"}, {"id": "a", "x": "cd"}, {"id": "c", "x": "abc"}]
    assert golden_record(members, ["id", "x"])["x"] == "abc"
    members = [{"id": "b", "x": "ab"}, {"id": "a", "x": "cd"}]
    assert golden_record(members, ["id", "x"])["x"] == "cd"


def test_evaluate_counts_transitive_pairs():
    records = [{"id": i, "t": t} for i, t in [("1", "A"), ("2", "A"), ("3", "B")]]
    result = MatchResult(pairs=[], clusters=[["1", "2", "3"]], candidate_pairs=0)
    metrics = evaluate(records, result, "t")
    assert metrics["predicted_pairs"] == 3
    assert metrics["true_positives"] == 1
    assert metrics["precision"] == round(1 / 3, 4)
    assert metrics["recall"] == 1.0
    assert metrics["blocking_recall"] == 0.0


def test_cli_on_sample_data(tmp_path, capsys):
    assert main(["run", str(DATA), "--out", str(tmp_path), "--truth-column", "entity_id"]) == 0
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary == json.loads(capsys.readouterr().out)
    assert summary["records"] == 32
    assert summary["candidate_pairs"] < summary["all_pairs"]
    ev = summary["evaluation"]
    assert ev["precision"] == 1.0
    assert ev["true_pairs"] == 14 and ev["true_positives"] == 13
    assert ev["blocking_recall"] == ev["recall"]  # the one miss is a blocking miss

    with (tmp_path / "review.csv").open() as fh:
        review = list(csv.DictReader(fh))
    assert [(r["left"], r["right"]) for r in review] == [("r31", "r32")]

    with (tmp_path / "golden.csv").open() as fh:
        golden = list(csv.DictReader(fh))
    assert len(golden) == summary["clusters"]
    assert "entity_id" not in golden[0]  # label column never leaks into matching output
    assert golden[0]["source_ids"] == "r01;r02;r03"
