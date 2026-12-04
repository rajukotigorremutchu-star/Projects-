import json
from pathlib import Path

import pytest

from calibkit.cli import ascii_diagram, compare, load_csv, main

DATA = Path(__file__).resolve().parents[1] / "data" / "scores.csv"


def test_load_sample_data_splits():
    splits = load_csv(DATA)
    assert set(splits) == {"calib", "test"}
    assert len(splits["calib"][0]) == len(splits["test"][0]) == 600


def test_compare_ranks_every_method_and_beats_uncalibrated():
    splits = load_csv(DATA)
    rows = compare(*splits["calib"], *splits["test"])
    by_name = {r["method"]: r for r in rows}
    assert set(by_name) == {"uncalibrated", "platt", "isotonic", "histogram"}
    assert rows == sorted(rows, key=lambda r: (r["ece"], r["brier"]))
    for name in ("platt", "isotonic", "histogram"):
        assert by_name[name]["ece"] < by_name["uncalibrated"]["ece"]
        assert by_name[name]["brier"] < by_name["uncalibrated"]["brier"]


def test_compare_writes_report(tmp_path, capsys):
    assert main(["compare", str(DATA), "--out", str(tmp_path), "--methods", "platt", "isotonic"]) == 0
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["n_fit"] == 600
    assert {r["method"] for r in report["results"]} == {"platt", "isotonic"}
    assert "ece" in capsys.readouterr().out


def test_diagram_command(capsys):
    assert main(["diagram", str(DATA), "--method", "platt", "--bins", "5"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "platt on test"
    assert len(out) == 2 + 5


def test_ascii_diagram_marks_confidence():
    text = ascii_diagram([0.9] * 4, [1, 1, 0, 0], n_bins=10, width=10)
    row = text.splitlines()[1]
    assert "+0.400" in row
    assert row.endswith("#####    | ")


def test_missing_column_and_split_errors(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("score,label\n0.5,1\n")
    assert main(["compare", str(bad)]) == 2
    assert main(["compare", str(DATA), "--eval-split", "holdout"]) == 2
    assert "error" in capsys.readouterr().err


def test_bad_value_reports_line(tmp_path):
    bad = tmp_path / "bad.csv"
    bad.write_text("score,label,split\n0.5,1,calib\nabc,0,test\n")
    with pytest.raises(ValueError, match="line 3"):
        load_csv(bad)
