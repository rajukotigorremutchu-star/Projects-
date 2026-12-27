import json

from joinaudit.cli import main


def run(capsys, *args):
    code = main(list(args))
    return code, capsys.readouterr()


def test_sample_data_report(capsys, data_dir):
    code, out = run(capsys, "check", str(data_dir / "orders.csv"), str(data_dir / "customers.csv"),
                    "--on", "customer_id", "--json")
    assert code == 0
    r = json.loads(out.out)
    assert r["left"]["rows"] == 200 and r["left"]["null_key_rows"] == 6
    assert r["right"]["duplicate_keys"] == 1
    assert r["cardinality"] == "M:N"
    assert r["predicted_rows"] == {"inner": 184, "left": 202, "right": 187, "full": 205}
    assert r["hot_keys"][0]["key"] == ["5"]
    assert {m["rule"] for m in r["near_misses"]} == {"leading_zeros", "whitespace", "numeric_format"}


def test_sample_data_gate_fails_on_duplicate_dimension_row(capsys, data_dir):
    code, out = run(capsys, "check", str(data_dir / "orders.csv"), str(data_dir / "customers.csv"),
                    "--on", "customer_id", "--expect", "N:1", "--max-fanout", "1.0")
    assert code == 1
    assert "customers keys repeated: 17 x2" in out.out
    assert "[fanout]" in out.out


def test_left_on_right_on_and_bad_input(capsys, tmp_path):
    a = tmp_path / "a.csv"
    b = tmp_path / "b.csv"
    a.write_text("cid\n1\n2\n")
    b.write_text("id\n1\n2\n")
    code, out = run(capsys, "check", str(a), str(b), "--left-on", "cid", "--right-on", "id",
                    "--expect", "1:1", "--min-left-match", "1")
    assert code == 0 and "OK: all expectations met" in out.out
    code, out = run(capsys, "check", str(a), str(b), "--on", "id")
    assert code == 2 and "not in header" in out.err
    code, out = run(capsys, "check", str(a), str(tmp_path / "nope.csv"), "--on", "cid")
    assert code == 2
