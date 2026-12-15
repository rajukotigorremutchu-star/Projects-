import json
from pathlib import Path

import pytest

from winagg.cli import main
from winagg.io import format_timestamp, parse_duration, parse_timestamp, read_events

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.mark.parametrize("text,seconds", [("90", 90), ("30s", 30), ("5m", 300), ("2h", 7200), ("1d", 86400)])
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("bad", ["", "5q", "-1m", "1.5h"])
def test_parse_duration_rejects(bad):
    with pytest.raises(ValueError):
        parse_duration(bad)


def test_parse_timestamp_forms():
    assert parse_timestamp(0) == 0
    assert parse_timestamp("1970-01-01T00:01:00Z") == 60
    assert parse_timestamp("1970-01-01T02:00:00+01:00") == 3600
    assert format_timestamp(60) == "1970-01-01T00:01:00Z"


@pytest.mark.parametrize("bad", ["2026-12-15 09:15:00", "yesterday", 1.5, True, None])
def test_parse_timestamp_rejects(bad):
    with pytest.raises(ValueError):
        parse_timestamp(bad)


def test_read_events_collects_rejects_with_line_numbers():
    lines = ['{"ts": 1, "key": "a", "value": 2}', "", "[1]", '{"ts": 1, "key": "", "value": 1}',
             '{"ts": 1, "key": "a", "value": "3"}', "{bad"]
    events, rejects = read_events(lines)
    assert len(events) == 1
    assert [r.line for r in rejects] == [3, 4, 5, 6]
    assert "not a JSON object" in rejects[0].reason


def test_custom_field_names():
    events, rejects = read_events(['{"t": 5, "user": "u", "amount": 1}'], "t", "user", "amount")
    assert not rejects and events[0].key == "u"


def test_cli_matches_expected_sample_output(tmp_path, capsys):
    out = tmp_path / "out.jsonl"
    dropped = tmp_path / "dropped.jsonl"
    code = main([str(DATA / "checkouts.jsonl"), "--window", "5m", "--max-delay", "1m",
                 "--lateness", "5m", "--iso", "--out", str(out), "--dropped", str(dropped)])
    assert code == 0
    assert out.read_text() == (DATA / "expected_emissions.jsonl").read_text()
    rows = [json.loads(line) for line in out.read_text().splitlines()]
    assert sum(r["kind"] == "late_update" for r in rows) == 2
    assert len(dropped.read_text().splitlines()) == 2
    err = capsys.readouterr().err
    assert "19 events, 2 rejected lines" in err and "line 16" in err


def test_cli_strict_fails_on_dropped_or_rejected(tmp_path):
    args = [str(DATA / "checkouts.jsonl"), "--window", "5m", "--out", str(tmp_path / "o.jsonl"), "--strict"]
    assert main(args) == 1


def test_cli_hopping_window(tmp_path):
    src = tmp_path / "e.jsonl"
    src.write_text('{"ts": 40, "key": "a", "value": 1}\n')
    out = tmp_path / "o.jsonl"
    assert main([str(src), "--window", "60", "--slide", "30", "--out", str(out)]) == 0
    assert len(out.read_text().splitlines()) == 2


def test_cli_usage_errors(tmp_path, capsys):
    assert main([str(tmp_path / "missing.jsonl"), "--window", "5m"]) == 2
    assert main([str(DATA / "checkouts.jsonl"), "--window", "1m", "--slide", "5m"]) == 2
    assert "gaps" in capsys.readouterr().err
