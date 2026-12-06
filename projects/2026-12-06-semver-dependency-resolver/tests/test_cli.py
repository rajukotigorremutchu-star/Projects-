import json
from pathlib import Path

from depsolve.cli import main

DATA = Path(__file__).resolve().parent.parent / "data"


def test_resolve_matches_expected_lockfile(tmp_path, capsys):
    out = tmp_path / "lock.json"
    assert main(["resolve", str(DATA / "registry.json"), str(DATA / "manifest.json"),
                 "--out", str(out)]) == 0
    assert json.loads(out.read_text()) == json.loads((DATA / "expected_lock.json").read_text())
    assert "1 backtracks" in capsys.readouterr().err


def test_resolve_with_stale_lock_keeps_locked_versions(capsys):
    assert main(["resolve", str(DATA / "registry.json"), str(DATA / "manifest.json"),
                 "--lock", str(DATA / "old_lock.json")]) == 0
    captured = capsys.readouterr()
    lock = json.loads(captured.out)["packages"]
    assert lock["httpcore"]["version"] == "2.2.3"
    assert lock["webframe"]["version"] == "2.3.0"
    assert "changed vs lockfile: none" in captured.err


def test_conflict_exit_code_and_explanation(capsys):
    code = main(["resolve", str(DATA / "registry.json"), str(DATA / "conflict_manifest.json")])
    err = capsys.readouterr().err
    assert code == 2
    assert "httpcore" in err and "authlib@1.2.0" in err and "<root>" in err


def test_versions_command(capsys):
    assert main(["versions", str(DATA / "registry.json"), "webframe", ">=2.4"]) == 0
    assert capsys.readouterr().out.split() == ["3.0.0", "2.4.1"]


def test_tree_command(capsys):
    assert main(["tree", str(DATA / "registry.json"), str(DATA / "manifest.json")]) == 0
    out = capsys.readouterr().out
    assert out.startswith("authlib@1.2.0\n")
    assert "└── markup@0.3.9" in out


def test_bad_registry_is_a_clean_error(tmp_path, capsys):
    bad = tmp_path / "reg.json"
    bad.write_text(json.dumps({"a": {"1.0": {}}}))
    assert main(["versions", str(bad), "a", "*"]) == 1
    assert "invalid semantic version" in capsys.readouterr().err
