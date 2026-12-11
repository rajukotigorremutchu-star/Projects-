import json
from pathlib import Path

from schemaevo.cli import main
from schemaevo.jsonl import infer_files, load_schema, read_jsonl, save_schema

DATA = Path(__file__).resolve().parent.parent / "data"
V1, V2 = str(DATA / "orders_v1.jsonl"), str(DATA / "orders_v2.jsonl")


def test_read_jsonl_collects_rejects_with_line_numbers():
    rejects = []
    rows = list(read_jsonl(V2, rejects))
    assert len(rows) == 4
    assert [(r.line, r.error.split(":")[0]) for r in rejects] == [
        (4, "invalid JSON"),
        (5, "line is not a JSON object"),
    ]


def test_schema_round_trip(tmp_path):
    schema, rejects = infer_files([V1])
    assert rejects == [] and schema["records"] == 6
    target = tmp_path / "s.json"
    save_schema(schema, target)
    assert load_schema(target) == schema


def test_load_schema_rejects_other_json(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text('{"hello": 1}')
    assert main(["check", "--old", str(bad), "--new", V2]) == 2


def test_infer_command_prints_table(capsys):
    assert main(["infer", V1]) == 0
    out = capsys.readouterr().out
    assert out.startswith("6 records, 12 fields")
    assert "note" in out and "optional" in out


def test_check_sample_data_backward(capsys):
    assert main(["check", "--old", V1, "--new", V2]) == 1
    captured = capsys.readouterr()
    assert "BREAKING channel: added_required" in captured.out
    assert "BREAKING customer.tier: added_required" in captured.out
    assert "mode=backward: INCOMPATIBLE (2 breaking)" in captured.out
    assert "orders_v2.jsonl:4" in captured.err


def test_check_json_report_and_modes(capsys, tmp_path):
    schema_file = tmp_path / "v2.json"
    assert main(["infer", V2, "-o", str(schema_file)]) == 0
    capsys.readouterr()
    assert main(["check", "--old", V1, "--new", str(schema_file), "--mode", "forward", "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["compatible"] is False
    assert {c["path"] for c in report["breaking"]} == {"amount", "customer.email", "status"}
    assert report["summary"]["changes"] == 7
    assert main(["check", "--old", V1, "--new", V2, "--mode", "none"]) == 0


def test_same_data_is_compatible(capsys):
    assert main(["check", "--old", V1, "--new", V1, "--mode", "full"]) == 0
    assert "no schema changes" in capsys.readouterr().out
