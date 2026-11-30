import json
from pathlib import Path

import pytest

from contractcheck import check_file, load_contract
from contractcheck.cli import main
from contractcheck.core import ContractError, check_rows

DATA = Path(__file__).resolve().parent.parent / "data"


def contract(**cols):
    return load_contract({"name": "t", "columns": cols})


def rules(report):
    return {(v.column, v.rule): v.count for v in report.violations}


def test_sample_matches_expected_report():
    c = load_contract(DATA / "orders.contract.json")
    got = check_file(c, DATA / "orders.csv").to_dict()
    expected = json.loads((DATA / "expected_report.json").read_text())
    assert got == expected


def test_clean_data_passes():
    c = contract(id={"type": "integer", "nullable": False}, ok={"type": "boolean"})
    r = check_rows(c, ["id", "ok"], [["1", "true"], ["2", ""]])
    assert r.ok and r.rows == 2


@pytest.mark.parametrize("typ,good,bad", [
    ("integer", "-12", "1.5"),
    ("decimal", "3.14", "NaN"),
    ("boolean", "Yes", "maybe"),
    ("date", "2026-02-28", "2026-02-30"),
    ("datetime", "2026-02-28T10:00:00", "yesterday"),
])
def test_type_checks(typ, good, bad):
    c = contract(x={"type": typ})
    assert rules(check_rows(c, ["x"], [[good], [bad]])) == {("x", "type"): 1}


def test_bounds_compare_numerically_not_lexically():
    c = contract(n={"type": "integer", "min": 2, "max": 10})
    r = check_rows(c, ["n"], [["9"], ["10"], ["11"], ["1"]])
    assert rules(r) == {("n", "max"): 1, ("n", "min"): 1}


def test_allowed_values_use_parsed_type():
    c = contract(n={"type": "integer", "allowed": [1, 2]})
    assert check_rows(c, ["n"], [["01"], ["2"]]).ok
    assert rules(check_rows(c, ["n"], [["3"]])) == {("n", "allowed"): 1}


def test_whitespace_only_counts_as_null():
    c = contract(x={"type": "string", "nullable": False})
    assert rules(check_rows(c, ["x"], [["  "]])) == {("x", "not_null"): 1}


def test_unique_and_composite_primary_key():
    c = load_contract({"columns": {"a": {"type": "integer"}, "b": {"unique": True}},
                       "primary_key": ["a", "b"]})
    r = check_rows(c, ["a", "b"], [["1", "x"], ["1", "y"], ["1", "x"], ["", "z"]])
    assert rules(r) == {("b", "unique"): 1, ("a,b", "primary_key_duplicate"): 1,
                        ("a,b", "primary_key_null"): 1}


def test_schema_drift_is_reported():
    c = contract(a={}, b={})
    r = check_rows(c, ["a", "c", "c"], [])
    assert not r.ok
    joined = " ".join(r.schema_errors)
    assert "missing columns: ['b']" in joined
    assert "unexpected columns: ['c']" in joined
    assert "duplicate header" in joined


def test_extra_columns_can_be_allowed():
    c = load_contract({"columns": {"a": {}}, "allow_extra_columns": True})
    assert check_rows(c, ["a", "z"], [["1", "2"]]).ok


def test_ragged_rows_and_row_count():
    c = load_contract({"columns": {"a": {}, "b": {}}, "row_count": {"max": 1}})
    r = check_rows(c, ["a", "b"], [["1", "2"], ["1"]])
    assert rules(r) == {(None, "row_width"): 1}
    assert "above maximum" in r.schema_errors[0]


def test_examples_are_capped_but_count_is_exact():
    c = contract(n={"type": "integer"})
    r = check_rows(c, ["n"], [["x"]] * 50)
    v = r.violations[0]
    assert v.count == 50 and len(v.examples) == 5 and v.examples[0]["line"] == 2


@pytest.mark.parametrize("bad", [
    {"columns": {}},
    {"columns": {"a": {"type": "float"}}},
    {"columns": {"a": {"nullabel": False}}},
    {"columns": {"a": {"pattern": "("}}},
    {"columns": {"a": {"type": "string", "min": 1}}},
    {"columns": {"a": {}}, "primary_key": ["b"]},
])
def test_invalid_contracts_rejected(bad):
    with pytest.raises(ContractError):
        load_contract(bad)


def test_cli_exit_codes(tmp_path, capsys):
    assert main([str(DATA / "orders.contract.json"), str(DATA / "orders.csv"),
                 "--out", str(tmp_path / "r.json")]) == 1
    good = tmp_path / "good.csv"
    good.write_text("order_id,customer_id,email,status,amount,is_gift,order_date\n"
                    "1,1,a@b.com,new,1.00,false,2026-05-01\n")
    assert main([str(DATA / "orders.contract.json"), str(good)]) == 0
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert main([str(bad), str(good)]) == 2
    empty = tmp_path / "empty.csv"
    empty.write_text("")
    assert main([str(DATA / "orders.contract.json"), str(empty)]) == 1
