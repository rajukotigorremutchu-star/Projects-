import json
from pathlib import Path

import pytest

from sketchprof.accuracy import compare, exact_columns
from sketchprof.cli import main, profile_files
from sketchprof.profile import Params, TableProfile

DATA = Path(__file__).resolve().parent.parent / "data"
PARTS = sorted(str(p) for p in DATA.glob("orders_*.csv"))


def write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return str(p)


def cols(report):
    return {c["column"]: c for c in report["columns"]}


def test_nulls_types_and_top_values(tmp_path):
    t = TableProfile()
    t.add_csv(write(tmp_path, "a.csv", "a,b,c\n1,x,\n2,y,NA\n3.5,x,hi\n"))
    r = cols(t.report(top=2))
    assert r["a"]["type"] == "float" and r["a"]["numeric"]["max"] == 3.5
    assert r["b"]["type"] == "string"
    assert r["b"]["top_values"][0] == {"value": "x", "count_upper": 2, "count_lower": 2}
    assert r["c"]["nulls"] == 2 and r["c"]["null_rate"] == pytest.approx(0.6667)


def test_merge_handles_columns_missing_from_a_partition(tmp_path):
    a = TableProfile()
    a.add_csv(write(tmp_path, "a.csv", "id,x\n1,a\n2,b\n"))
    b = TableProfile()
    b.add_csv(write(tmp_path, "b.csv", "id,y\n3,c\n"))
    a.merge(b)
    r = cols(a.report())
    assert a.rows == 3
    assert r["x"]["rows"] == 3 and r["x"]["nulls"] == 1
    assert r["y"]["rows"] == 3 and r["y"]["nulls"] == 2


def test_merge_rejects_different_params():
    with pytest.raises(ValueError):
        TableProfile(Params(hll_p=10)).merge(TableProfile(Params(hll_p=12)))


def test_partition_merge_equals_single_pass_for_hll_and_cms():
    merged = profile_files(PARTS, Params())
    single = TableProfile()
    for p in PARTS:
        single.add_csv(p)
    for name, col in merged.columns.items():
        other = single.columns[name]
        assert col.distinct.registers == other.distinct.registers
        assert col.frequent.table == other.frequent.table
        assert col.rows == other.rows and col.nulls == other.nulls


def test_state_roundtrip_through_json():
    t = profile_files(PARTS[:1], Params())
    again = TableProfile.from_dict(json.loads(json.dumps(t.to_dict())))
    assert again.report() == t.report()


def test_sample_profile_findings():
    r = cols(profile_files(PARTS, Params()).report())
    assert r["order_id"]["near_unique"] and r["order_id"]["top_values"] == []
    assert r["amount"]["type"] == "mixed"  # 'n/a' and '-' cells are not numbers
    assert r["coupon"]["null_rate"] > 0.9
    assert r["country"]["top_values"][0]["value"] == "US"
    assert r["items"]["type"] == "integer"


def test_sample_accuracy_against_exact():
    table = profile_files(PARTS, Params())
    rows = compare(table, exact_columns(PARTS))
    for row in rows:
        assert row["distinct_rel_error"] < 0.03
        # heavy hitters are only meaningful where counts are well above the
        # Count-Min overcount bound (~4 here); amount's top counts are 5-6
        if row["column"] in {"day", "customer_id", "country", "items", "coupon"}:
            assert row["top_recall"] == 1.0
        if row["quantile_max_rank_error"] is not None:
            assert row["quantile_max_rank_error"] < 0.02


def test_cli_profile_save_and_merge(tmp_path, capsys):
    s1, s2 = str(tmp_path / "s1.json"), str(tmp_path / "s2.json")
    assert main(["profile", PARTS[0], "--state-out", s1]) == 0
    assert main(["profile", PARTS[1], "--state-out", s2]) == 0
    capsys.readouterr()
    assert main(["merge", s1, s2, "--json"]) == 0
    merged = json.loads(capsys.readouterr().out)
    assert merged["rows"] == 3000
    assert main(["profile", *PARTS, "--json"]) == 0
    direct = json.loads(capsys.readouterr().out)
    assert cols(merged)["country"] == cols(direct)["country"]


def test_cli_text_output(capsys):
    assert main(["profile", *PARTS]) == 0
    out = capsys.readouterr().out
    assert "3000 rows from 2 partition(s)" in out
    assert "near-unique: top values omitted" in out


def test_cli_compare_gate(capsys):
    assert main(["compare", *PARTS, "--max-distinct-error", "0.05", "--max-rank-error", "0.02"]) == 0
    # a tiny HLL (16 registers) cannot meet a 1% distinct-count target
    assert main(["compare", *PARTS, "--hll-p", "4", "--max-distinct-error", "0.01"]) == 1
    assert "FAIL" in capsys.readouterr().err


def test_cli_errors(tmp_path, capsys):
    assert main(["profile", str(tmp_path / "missing.csv")]) == 2
    assert main(["profile", write(tmp_path, "empty.csv", "")]) == 2
    assert "error" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["profile", PARTS[0], "--quantiles", "0.5,1.5"])
