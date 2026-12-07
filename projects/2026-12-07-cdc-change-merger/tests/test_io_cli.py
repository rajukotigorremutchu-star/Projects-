import csv
import json
from pathlib import Path

import pytest

from cdcmerge.cli import main
from cdcmerge.merge import Row, Snapshot
from cdcmerge.snapshot_io import read_snapshot, write_state

DATA = Path(__file__).resolve().parent.parent / "data"
ARGS = ["apply", "--events", str(DATA / "events.jsonl"),
        "--snapshot", str(DATA / "customers_state.csv"), "--key", "customer_id"]


def read_csv(path):
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def test_state_round_trip(tmp_path):
    s = Snapshot({("1",): Row({"id": "1", "x": None}, lsn=4),
                  ("2",): Row({"id": "2", "x": "b"}, lsn=6, deleted=True)})
    write_state(tmp_path / "s.csv", s, ["id", "x"])
    loaded, cols = read_snapshot(tmp_path / "s.csv", ["id"])
    assert cols == ["id", "x"]
    assert loaded.rows == s.rows


def test_missing_snapshot_is_empty_and_bad_snapshot_errors(tmp_path):
    snap, cols = read_snapshot(tmp_path / "nope.csv", ["id"])
    assert snap.rows == {} and cols == ["id"]
    (tmp_path / "dup.csv").write_text("id,x\n1,a\n1,b\n")
    with pytest.raises(ValueError, match="duplicate key"):
        read_snapshot(tmp_path / "dup.csv", ["id"])
    with pytest.raises(ValueError, match="lacks key"):
        read_snapshot(tmp_path / "dup.csv", ["customer_id"])


def test_cli_on_sample_data(tmp_path, capsys):
    assert main([*ARGS, "--out", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["watermark_before"] == 1020
    assert report["watermark_after"] == 1031
    assert report["net_changes"] == {"insert": 3, "update": 3, "delete": 1}
    assert report["stats"]["stale"] == 2 and report["stats"]["duplicate"] == 1
    assert [r["line"] for r in report["rejects"]] == [13, 14]
    assert sorted(a["kind"] for a in report["anomalies"]) == [
        "before_image_mismatch", "conflicting_duplicate",
        "delete_on_missing", "update_on_missing"]

    table = {r["customer_id"]: r for r in read_csv(tmp_path / "table.csv")}
    assert sorted(table, key=int) == ["1", "2", "3", "4", "7", "8", "9"]
    assert table["3"]["city"] == "Shenzhen"
    assert table["9"]["email"] == "ivan.petrov@example.com"
    state = read_csv(tmp_path / "state.csv")
    assert [r["customer_id"] for r in state][-1] == "10"
    assert "watermark 1020 -> 1031" in capsys.readouterr().out


def test_rerunning_on_output_state_is_a_no_op(tmp_path):
    first, second = tmp_path / "a", tmp_path / "b"
    main([*ARGS, "--out", str(first)])
    args = [a if a != str(DATA / "customers_state.csv") else str(first / "state.csv")
            for a in ARGS]
    main([*args, "--out", str(second)])
    assert (first / "state.csv").read_text() == (second / "state.csv").read_text()
    report = json.loads((second / "report.json").read_text())
    assert report["net_changes"] == {"insert": 0, "update": 0, "delete": 0}


def test_strict_mode_and_fail_on_anomaly(tmp_path):
    code = main([*ARGS, "--out", str(tmp_path), "--mode", "strict", "--fail-on-anomaly"])
    assert code == 2
    table = {r["customer_id"]: r for r in read_csv(tmp_path / "table.csv")}
    assert "8" not in table and table["4"]["tier"] == "silver"


def test_tombstone_retention_and_bad_input(tmp_path, capsys):
    main([*ARGS, "--out", str(tmp_path), "--tombstone-retention", "5"])
    report = json.loads((tmp_path / "report.json").read_text())
    # cutoff 1031 - 5 = 1026: tombstones 6 (lsn 1020) and 5 (lsn 1024) go, 10 stays
    assert report["tombstones_compacted"] == 2
    assert report["tombstones"] == 1
    assert main(["apply", "--events", str(tmp_path / "missing.jsonl"), "--key", "id",
                 "--out", str(tmp_path / "x")]) == 1
    assert "error" in capsys.readouterr().err
