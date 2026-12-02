import json
from datetime import datetime
from pathlib import Path

from cronspec.cli import main
from cronspec.lint import lint, split_line

DATA = Path(__file__).resolve().parent.parent / "data"
NOW = datetime(2026, 12, 2, 0, 0)


def codes(report):
    return {(f.code, f.line_no) for f in report.findings}


def test_split_line_handles_macros_and_fields():
    assert split_line("@daily /bin/job --x") == ("@daily", "/bin/job --x")
    assert split_line("*/5 * * * 1 run.sh a") == ("*/5 * * * 1", "run.sh a")


def test_detects_each_problem_type():
    text = "\n".join([
        "MAILTO=ops",           # 1: env line, skipped
        "0 3 30 2 * a.sh",      # 2: never runs
        "0 25 * * * b.sh",      # 3: parse error
        "* * * * * c.sh",       # 4: every minute
        "0 8 1-7 * MON d.sh",   # 5: dom-or-dow
        "@daily e.sh",          # 6
        "0 0 * * * e.sh",       # 7: duplicate of 6
        "0 4 * * *",            # 8: missing command
    ])
    report = lint(text, NOW, hours=1, max_concurrent=5)
    assert codes(report) == {
        ("never-runs", 2), ("parse-error", 3), ("every-minute", 4),
        ("dom-or-dow", 5), ("duplicate", 7), ("missing-command", 8),
    }
    assert report.has_errors
    assert [f.severity for f in report.findings][:3] == ["error"] * 3


def test_start_collisions_are_counted_per_minute():
    text = "0 * * * * a.sh\n0 * * * * b.sh\n0 */2 * * * c.sh\n"
    report = lint(text, NOW, hours=4, max_concurrent=2)
    assert [(m.hour, n) for m, n in report.peak_minutes] == [(2, 3), (4, 3)]
    assert any(f.code == "start-collision" for f in report.findings)


def test_clean_crontab_has_no_findings():
    report = lint("15 2 * * * backup.sh\n45 3 * * SUN rotate.sh\n", NOW)
    assert report.findings == []
    assert not report.has_errors


def test_sample_crontab_matches_expected_report(capsys):
    exit_code = main(["lint", str(DATA / "crontab.txt"), "--now", NOW.isoformat(),
                      "--hours", "24", "--json"])
    assert exit_code == 1  # the sample deliberately contains errors
    actual = json.loads(capsys.readouterr().out)
    expected = json.loads((DATA / "expected_lint.json").read_text())
    assert actual == expected


def test_cli_next_prints_runs(capsys):
    assert main(["next", "0 9 * * MON", "--after", "2026-12-02T00:00", "-n", "2"]) == 0
    assert capsys.readouterr().out.splitlines() == ["2026-12-07 09:00 Mon", "2026-12-14 09:00 Mon"]


def test_cli_next_reports_bad_expression(capsys):
    assert main(["next", "61 * * * *"]) == 2
    assert "minute" in capsys.readouterr().err
