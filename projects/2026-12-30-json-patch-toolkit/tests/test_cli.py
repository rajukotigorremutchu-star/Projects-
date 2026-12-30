import json
from pathlib import Path

from jsonpatchkit.cli import main

DATA = Path(__file__).resolve().parent.parent / "data"
V1, V2 = str(DATA / "service_v1.json"), str(DATA / "service_v2.json")


def test_diff_then_apply(tmp_path, capsys):
    out = tmp_path / "p.json"
    assert main(["diff", V1, V2, "-o", str(out), "--stats"]) == 0
    assert "8 ops (3 add, 1 remove, 4 replace)" in capsys.readouterr().err
    assert main(["apply", V1, str(out)]) == 0
    assert json.loads(capsys.readouterr().out) == json.loads(Path(V2).read_text())


def test_diff_exit_code(capsys):
    assert main(["diff", "--exit-code", V1, V2]) == 1
    capsys.readouterr()
    assert main(["diff", "--exit-code", V1, V1]) == 0
    assert json.loads(capsys.readouterr().out) == []


def test_check_reports_conflict_with_exit_1(tmp_path, capsys):
    patch = tmp_path / "g.json"
    main(["diff", "--guard", V1, V2, "-o", str(patch)])
    assert main(["check", V1, str(patch)]) == 0
    assert "apply cleanly" in capsys.readouterr().out
    assert main(["check", str(DATA / "service_v1_edited.json"), str(patch)]) == 1
    assert "conflict: op #9 (test)" in capsys.readouterr().err


def test_bad_input_exit_2(tmp_path, capsys):
    assert main(["check", V1, str(DATA / "bad_patch.json")]) == 2
    assert "leading zeros" in capsys.readouterr().err
    broken = tmp_path / "broken.json"
    broken.write_text("{\"a\": ")
    assert main(["apply", str(broken), str(DATA / "bad_patch.json")]) == 2
    assert "invalid JSON at line 1" in capsys.readouterr().err
    assert main(["get", V1, "/nope"]) == 2


def test_get(capsys):
    assert main(["--indent", "0", "get", V1, "/annotations/team~1owner"]) == 0
    assert capsys.readouterr().out.strip() == '"payments"'
