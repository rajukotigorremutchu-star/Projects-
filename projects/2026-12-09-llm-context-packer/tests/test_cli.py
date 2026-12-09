import json
from pathlib import Path

import pytest

from ctxpack.cli import main
from ctxpack.request import RequestError, items_from_request

DATA = Path(__file__).resolve().parent.parent / "data" / "support_request.json"


def test_request_conversion_pins_system_and_last_message():
    items = items_from_request(json.loads(DATA.read_text()))
    by_id = {i.id: i for i in items}
    assert by_id["system"].pinned
    assert by_id["msg-4"].pinned and not by_id["msg-3"].pinned
    assert by_id["kb-104"].priority == pytest.approx(0.91)
    assert by_id["kb-104"].truncatable


@pytest.mark.parametrize("bad", [[], {"messages": "x"}, {"messages": [{}]},
                                 {"documents": [{"text": "a", "score": "high"}]}])
def test_request_validation(bad):
    with pytest.raises(RequestError):
        items_from_request(bad)


def test_cli_text_report(capsys):
    assert main(["pack", str(DATA), "--budget", "400", "--reserve", "80", "--dedup", "0.8"]) == 0
    out = capsys.readouterr().out
    assert "limit 320" in out
    assert "near-duplicate of kb-104" in out


def test_cli_json_respects_limit_and_is_deterministic(capsys):
    args = ["pack", str(DATA), "--budget", "300", "--reserve", "60", "--format", "json"]
    assert main(args) == 0
    first = capsys.readouterr().out
    assert main(args) == 0
    assert capsys.readouterr().out == first
    data = json.loads(first)
    assert data["used"] <= data["limit"] == 240
    assert sum(d["tokens"] for d in data["decisions"]) == data["used"]
    assert data["messages"][-1]["content"].startswith("Yes, the secret rotation")


def test_cli_budget_error_exit_code(capsys):
    assert main(["pack", str(DATA), "--budget", "100", "--reserve", "50"]) == 1
    assert "pinned items need" in capsys.readouterr().err


def test_cli_bad_file_exit_code(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert main(["pack", str(bad), "--budget", "100"]) == 2
