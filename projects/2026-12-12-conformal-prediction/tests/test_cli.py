import json
from pathlib import Path

import pytest

from conformkit.cli import main

DATA = Path(__file__).resolve().parents[1] / "data"


def run_json(capsys, *argv):
    assert main([*argv, "--json"]) == 0
    return json.loads(capsys.readouterr().out)


def test_regress_on_sample(capsys):
    out = run_json(capsys, "regress", str(DATA / "regression.csv"), "--group-col", "segment")
    absolute = out["methods"]["absolute"]
    normalized = out["methods"]["normalized"]
    assert out["n_calibration"] == 500
    # Fixed-width intervals under-cover the noisy segment; normalized ones narrow the gap.
    groups = {g["group"]: g for g in absolute["groups"]}
    assert groups["noisy"]["status"] == "under"
    ngroups = {g["group"]: g for g in normalized["groups"]}
    assert ngroups["noisy"]["coverage"] > groups["noisy"]["coverage"]
    assert normalized["mean_width"] < absolute["mean_width"]


def test_classify_on_sample(capsys):
    out = run_json(capsys, "classify", str(DATA / "classification.csv"))
    m = out["methods"]
    assert out["classes"] == ["a", "b", "c"]
    assert m["aps"]["empty_sets"] == 0
    assert m["aps"]["coverage"] >= m["aps-randomized"]["coverage"]
    assert m["aps-randomized"]["mean_set_size"] < m["aps"]["mean_set_size"]
    assert m["lac"]["mean_set_size"] < m["aps"]["mean_set_size"]


def test_table_output_and_small_calibration_warning(tmp_path, capsys):
    csv_path = tmp_path / "tiny.csv"
    csv_path.write_text("y,pred,sigma,split\n1,0,1,calib\n2,0,1,calib\n3,0,1,test\n")
    assert main(["regress", str(csv_path), "--methods", "absolute"]) == 0
    captured = capsys.readouterr()
    assert "absolute" in captured.out and "qhat=inf" in captured.out
    assert "warning" in captured.err


def test_errors(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("y,pred,split\n1,x,calib\n1,0,test\n")
    with pytest.raises(SystemExit, match="non-numeric"):
        main(["regress", str(bad), "--methods", "absolute"])
    with pytest.raises(SystemExit, match="no rows"):
        main(["regress", str(bad), "--eval-split", "holdout"])
    probs = tmp_path / "p.csv"
    probs.write_text("p_a,p_b,label,split\n0.5,0.6,a,calib\n0.5,0.5,a,test\n")
    with pytest.raises(SystemExit, match="sum to"):
        main(["classify", str(probs)])
    assert main(["regress", str(bad), "--alpha", "1.5"]) == 2
