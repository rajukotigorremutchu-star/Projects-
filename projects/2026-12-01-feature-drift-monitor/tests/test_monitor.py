import json
import random
from pathlib import Path

import pytest

from driftwatch.cli import main
from driftwatch.monitor import Thresholds, build_report, compare_column, infer_kind, read_columns

DATA = Path(__file__).resolve().parent.parent / "data"


def _num(rng, mu, n=300):
    return [f"{rng.gauss(mu, 1):.4f}" for _ in range(n)]


def test_infer_kind():
    assert infer_kind(["1", "2.5", "", "-3e2"]) == "numeric"
    assert infer_kind(["1", "x"]) == "categorical"
    assert infer_kind(["", ""]) == "categorical"
    assert infer_kind(["nan", "1"]) == "categorical"


def test_stable_numeric_column_is_ok():
    # PSI is noisy on small samples (~0.06 expected at 300 rows, 10 bins),
    # so the "no drift" case uses enough rows for the 0.1 warn line to hold.
    rng = random.Random(1)
    res = compare_column("x", _num(rng, 0, 3000), _num(rng, 0, 3000), Thresholds())
    assert res.status == "ok", res.reasons


def test_shifted_numeric_column_drifts():
    rng = random.Random(1)
    res = compare_column("x", _num(rng, 0), _num(rng, 1), Thresholds())
    assert res.status == "drift"
    assert res.metrics["ks_pvalue"] < 0.01


def test_non_numeric_value_in_numeric_column_is_drift():
    rng = random.Random(1)
    cur = _num(rng, 0)
    cur[5] = "n/a"
    res = compare_column("x", _num(rng, 0), cur, Thresholds())
    assert res.status == "drift"
    assert "non-numeric" in res.reasons[0]


def test_missing_rate_increase_warns():
    base = ["a", "b"] * 100
    cur = ["a", "b"] * 80 + [""] * 40
    res = compare_column("c", base, cur, Thresholds())
    assert res.status == "warn"
    assert "missing rate" in res.reasons[0]


def test_small_sample_is_not_tested():
    res = compare_column("x", ["1", "2"], ["100", "200"], Thresholds())
    assert res.status == "ok"
    assert "too few" in res.reasons[0]


def test_missing_and_unexpected_columns():
    base = {"a": ["x"] * 50, "b": ["1"] * 50}
    cur = {"a": ["x"] * 50, "z": ["1"] * 50}
    report = build_report(base, cur)
    assert report["columns"][0] == {"column": "b", "kind": "numeric", "status": "missing_column",
                                    "reasons": ["column absent from current data"], "metrics": {}}
    assert report["unexpected_columns"] == ["z"]


def test_read_columns_rejects_ragged_rows(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("a,b\n1,2\n3\n")
    with pytest.raises(ValueError, match=":3:"):
        read_columns(p)


def test_sample_report_matches_expected():
    report = build_report(read_columns(DATA / "baseline.csv"), read_columns(DATA / "current.csv"),
                          ignore=["application_id"])
    expected = json.loads((DATA / "expected_report.json").read_text())
    assert report == expected
    status = {c["column"]: c["status"] for c in report["columns"]}
    assert status == {"channel": "drift", "income": "drift", "employment_type": "warn",
                      "age": "ok", "credit_score": "ok", "loan_amount": "ok", "region": "ok"}


def test_cli_exit_codes(tmp_path, capsys):
    base, cur = str(DATA / "baseline.csv"), str(DATA / "current.csv")
    out = tmp_path / "r.json"
    assert main([base, cur, "--ignore", "application_id", "--out", str(out)]) == 1
    assert json.loads(out.read_text())["summary"]["drift"] == 2
    assert main([base, base, "--ignore", "application_id"]) == 0
    assert main([base, str(tmp_path / "nope.csv")]) == 2
    assert main([base, cur, "--psi-warn", "0.3", "--psi-drift", "0.2"]) == 2
    assert "summary:" in capsys.readouterr().out
