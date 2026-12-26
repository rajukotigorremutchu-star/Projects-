import json
from pathlib import Path

from helpers import call, final, make_run, ok

from tracelint.cli import main
from tracelint.lint import lint_runs, should_fail
from tracelint.trace import LoadError

DATA = Path(__file__).resolve().parent.parent / "data"


def test_clean_run_has_no_findings_and_passes():
    report = lint_runs([make_run(call("c1", "a"), ok("c1"), final())])
    assert report.findings == [] and report.clean_runs() == ["r"]
    assert not should_fail(report, "warning")


def test_fail_thresholds():
    warn_only = lint_runs([make_run(*[x for i in range(3) for x in (call(f"c{i}", "a"), ok(f"c{i}"))], final())])
    assert warn_only.worst_severity() == "warning"
    assert should_fail(warn_only, "warning") and not should_fail(warn_only, "error")
    assert not should_fail(warn_only, "never")
    load_only = lint_runs([], load_errors=[LoadError(3, "bad")])
    assert should_fail(load_only, "error")


def test_disable_by_id_or_name():
    run = make_run(call("c1", "a"), final())
    assert lint_runs([run], disabled={"TL001"}).findings == []
    assert lint_runs([run], disabled={"dangling-call"}).findings == []


def test_sample_data_findings(capsys):
    code = main([str(DATA / "traces.jsonl"), "--tools", str(DATA / "tools.json"), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert report["runs"] == 8
    assert report["clean_runs"] == ["clean-weather", "clean-order-status"]
    assert report["counts"] == {"error": 6, "warning": 6, "load_error": 1}
    flagged = {(f["run_id"], f["rule"]) for f in report["findings"]}
    assert ("loop-search", "TL004") in flagged
    assert ("cycle-search-open", "TL005") in flagged
    assert ("dangling-ticket", "TL001") in flagged
    assert ("ignored-refund-error", "TL006") in flagged
    assert ("no-final-bad-tools", "TL007") in flagged
    assert ("orphan-results", "TL002") in flagged


def test_cli_text_output_and_exit_codes(capsys, tmp_path):
    clean = tmp_path / "clean.jsonl"
    clean.write_text("\n".join(json.dumps(e) for e in [
        {"run_id": "x", "seq": 1, "type": "tool_call", "call_id": "c", "tool": "t", "args": {}},
        {"run_id": "x", "seq": 2, "type": "tool_result", "call_id": "c", "ok": True},
        {"run_id": "x", "seq": 3, "type": "final", "content": "ok"},
    ]))
    assert main([str(clean)]) == 0
    assert "1 runs, 1 clean, 0 errors" in capsys.readouterr().out
    assert main([str(tmp_path / "missing.jsonl")]) == 2


def test_cli_token_budget_flags_long_runs(capsys):
    code = main([str(DATA / "traces.jsonl"), "--token-budget", "4000", "--disable", "TL007",
                 "--disable", "TL001", "--disable", "TL002", "--fail-on", "error"])
    out = capsys.readouterr().out
    assert "loop-search [run] error TL010 token-budget: 4380 tokens" in out
    assert "cycle-search-open [run] error TL010" in out
    assert code == 1
