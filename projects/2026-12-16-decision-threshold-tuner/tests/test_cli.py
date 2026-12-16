import json
from pathlib import Path

import pytest

from threshtune.cli import load_csv, main

DATA = Path(__file__).resolve().parent.parent / "data"


def test_sample_data_shape():
    scores, labels, groups = load_csv(str(DATA / "validation.csv"), "score", "label", "channel")
    assert len(scores) == 1500 and sum(labels) == 125
    assert set(groups) == {"online", "in_store"}


def test_json_report_on_sample_data(capsys):
    code = main([str(DATA / "validation.csv"), "--fn-cost", "10", "--group-col", "channel",
                 "--eval", str(DATA / "test.csv"), "--bootstrap", "50", "--json"])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["selection"]["threshold"] == pytest.approx(0.3719)
    assert out["selection"]["value"] == 386.0
    assert out["bayes_threshold_if_calibrated"] == pytest.approx(1 / 11)
    assert set(out["groups"]) == {"in_store", "online"}
    assert out["eval"]["tp"] + out["eval"]["fn"] == 119
    assert out["bootstrap"]["resamples"] == 50


def test_text_output(capsys):
    assert main([str(DATA / "validation.csv"), "--objective", "precision", "--min-precision", "0.6"]) == 0
    text = capsys.readouterr().out
    assert "threshold=0.5670" in text and "precision=0.6036" in text


def test_infeasible_constraint_exits_1(tmp_path, capsys):
    f = tmp_path / "v.csv"
    f.write_text("score,label\n0.9,0\n0.1,1\n")
    assert main([str(f), "--objective", "precision", "--min-precision", "0.6"]) == 1
    assert "no threshold" in capsys.readouterr().out


@pytest.mark.parametrize("body,needle", [
    ("score,label\nabc,1\n", "not a number"),
    ("score,label\n0.5,yes\n", "label must be 0 or 1"),
    ("s,label\n0.5,1\n", "missing column"),
])
def test_bad_input_exits_2(tmp_path, capsys, body, needle):
    f = tmp_path / "bad.csv"
    f.write_text(body)
    assert main([str(f)]) == 2
    assert needle in capsys.readouterr().err
