import json
import os

from walkv.cli import main
from walkv.store import WAL_NAME

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


def test_put_get_del_dump(tmp_path, capsys):
    d = str(tmp_path)
    assert main(["put", d, "a", "1"]) == 0
    assert main(["put", d, "b", "2"]) == 0
    assert main(["del", d, "a"]) == 0
    capsys.readouterr()
    assert main(["get", d, "a"]) == 1
    assert main(["get", d, "b"]) == 0
    assert capsys.readouterr().out.strip() == "2"
    assert main(["dump", d]) == 0
    assert capsys.readouterr().out == "b\t2\n"


def test_load_inspect_compact(tmp_path, capsys, workload_path):
    d = str(tmp_path)
    assert main(["load", d, workload_path]) == 0
    assert "seq 14, 9 keys" in capsys.readouterr().out
    assert main(["inspect", d, "--json"]) == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["records"] == 14 and doc["stop"] == "eof" and doc["last_seq"] == 14
    assert main(["compact", d]) == 0
    assert main(["get", d, "user:ana"]) == 0
    assert capsys.readouterr().out.strip().endswith("café-owner")


def test_recover_strict_exit_code(tmp_path, capsys):
    d = str(tmp_path)
    main(["put", d, "a", "1"])
    main(["put", d, "b", "2"])
    raw = bytearray((tmp_path / WAL_NAME).read_bytes())
    raw[14] ^= 0x40
    (tmp_path / WAL_NAME).write_bytes(bytes(raw))
    capsys.readouterr()
    assert main(["inspect", d]) == 1
    assert "MID-LOG CORRUPTION" in capsys.readouterr().out
    assert main(["recover", d, "--strict"]) == 1
    assert "strict mode" in capsys.readouterr().err


def test_crashtest_text_and_json(capsys, workload_path):
    assert main(["crashtest", workload_path, "--flips", "40"]) == 0
    out = capsys.readouterr().out
    assert out.count("PASS") == 3
    assert main(["crashtest", workload_path, "--flips", "10", "--json"]) == 0
    assert [s["name"] for s in json.loads(capsys.readouterr().out)] == [
        "truncate", "bitflip", "compaction-crash"]


def test_crashtest_bad_workload_is_usage_error(capsys):
    assert main(["crashtest", os.path.join(DATA, "bad_workload.jsonl")]) == 2
    assert "unknown op" in capsys.readouterr().err
