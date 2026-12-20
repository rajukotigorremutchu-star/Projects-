import csv
import json
from pathlib import Path

from labelaudit.cli import main

DATA = Path(__file__).resolve().parents[1] / "data" / "tickets.csv"


def test_sample_audit_finds_injected_noise(tmp_path, capsys):
    out_json = tmp_path / "audit.json"
    out_csv = tmp_path / "review.csv"
    code = main(["audit", str(DATA), "--id-col", "ticket_id", "--truth-col", "true_label",
                 "--json", str(out_json), "--issues-csv", str(out_csv)])
    assert code == 0
    report = json.loads(out_json.read_text())
    d = report["detection"]
    # Measured on the seeded sample (47 injected flips); a regression guard, not a general claim.
    assert d["actual_issues"] == 47
    assert d["recall"] >= 0.9 and d["precision"] >= 0.7
    assert d["suggestion_accuracy"] >= 0.9
    with out_csv.open() as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == len(report["issues"]) and rows[0]["id"].startswith("T")
    assert "confident joint" in capsys.readouterr().out


def test_fail_above_gate(capsys):
    assert main(["audit", str(DATA), "--top", "0", "--fail-above", "0.05"]) == 1
    assert main(["audit", str(DATA), "--top", "0", "--fail-above", "0.5"]) == 0


def test_bad_input_exits_2(tmp_path, capsys):
    assert main(["audit", str(tmp_path / "missing.csv")]) == 2
    bad = tmp_path / "bad.csv"
    bad.write_text("body,label\nhello,a\n")
    assert main(["audit", str(bad)]) == 2
    assert "missing columns" in capsys.readouterr().err
    empty = tmp_path / "empty_label.csv"
    empty.write_text("text,label\nhello,\n")
    assert main(["audit", str(empty)]) == 2
