import json

from retrysim.cli import main


def test_compare_table(data_dir, capsys):
    assert main(["compare", str(data_dir / "outage.json")]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0].startswith("policy")
    assert "jitter+budget+breaker" in out


def test_compare_json_and_policy_filter(data_dir, capsys):
    code = main(["compare", str(data_dir / "outage.json"), "--policy", "no-retry",
                 "--policy", "immediate-x4", "--json"])
    assert code == 0
    d = json.loads(capsys.readouterr().out)
    assert [r["policy"] for r in d["results"]] == ["no-retry", "immediate-x4"]
    assert d["gate_failures"] == []


def test_gate_failure_exit_code(data_dir, capsys):
    code = main(["compare", str(data_dir / "outage.json"), "--max-amplification", "1.2"])
    assert code == 1
    assert "GATE FAILED immediate-x4: amplification" in capsys.readouterr().out


def test_gates_pass_for_guarded_policy(data_dir):
    assert main(["compare", str(data_dir / "hard_down.json"), "--policy", "jitter+breaker",
                 "--max-amplification", "1.0", "--max-overload-seconds", "0"]) == 0


def test_run_timeline(data_dir, capsys):
    assert main(["run", str(data_dir / "outage.json"), "--policy", "immediate-x4", "--bucket", "10"]) == 0
    out = capsys.readouterr().out
    assert "load bar (| = capacity)" in out
    assert "|" in out.splitlines()[-1]


def test_run_json(data_dir, capsys):
    assert main(["run", str(data_dir / "outage.json"), "--policy", "no-retry", "--json"]) == 0
    d = json.loads(capsys.readouterr().out)
    assert d["amplification"] == 1.0 and len(d["load_by_second"]) >= 89


def test_bad_input_exit_2(tmp_path, data_dir, capsys):
    assert main(["compare", str(tmp_path / "missing.json")]) == 2
    assert main(["run", str(data_dir / "outage.json"), "--policy", "nope"]) == 2
    assert "error" in capsys.readouterr().err
