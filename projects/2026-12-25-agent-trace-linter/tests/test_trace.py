import json

import pytest

from tracelint.trace import canonical_args, load_tool_specs, parse_event, parse_lines


def line(**obj):
    return json.dumps(obj)


def test_runs_are_grouped_and_sorted_by_seq():
    runs, errors = parse_lines([
        line(run_id="a", seq=2, type="final", content="x"),
        line(run_id="b", seq=1, type="user", content="hi"),
        line(run_id="a", seq=1, type="user", content="hi"),
    ])
    assert errors == []
    assert [r.run_id for r in runs] == ["a", "b"]
    assert [e.seq for e in runs[0].events] == [1, 2]


def test_bad_lines_become_load_errors_with_line_numbers():
    runs, errors = parse_lines([
        "not json",
        "",
        line(run_id="a", seq=1, type="teleport"),
        line(run_id="a", seq=2, type="tool_call", tool="x"),
        line(run_id="a", seq=3, type="tool_result", call_id="c", ok="yes"),
        line(run_id="a", seq=4, type="user"),
        line(run_id="a", seq=4, type="user"),
    ])
    assert [e.line for e in errors] == [1, 3, 4, 5, 7]
    assert "unknown event type" in errors[1].message
    assert "missing 'call_id'" in errors[2].message
    assert "duplicate seq 4" in errors[4].message
    assert len(runs) == 1 and len(runs[0].events) == 1


@pytest.mark.parametrize("obj, reason", [
    ([], "JSON object"),
    ({"seq": 1, "type": "user"}, "run_id"),
    ({"run_id": "a", "seq": True, "type": "user"}, "seq"),
    ({"run_id": "a", "seq": 1, "type": "assistant", "tokens_in": -5}, "tokens_in"),
    ({"run_id": "a", "seq": 1, "type": "tool_call", "call_id": "c", "tool": "t", "args": [1]}, "args"),
])
def test_parse_event_rejects(obj, reason):
    with pytest.raises(ValueError, match=reason):
        parse_event(obj, 1)


def test_canonical_args_ignores_key_order():
    assert canonical_args({"b": 1, "a": [2]}) == canonical_args({"a": [2], "b": 1})


def test_load_tool_specs(tmp_path):
    path = tmp_path / "tools.json"
    path.write_text(json.dumps({"tools": [
        {"name": "a", "required": ["x"], "properties": ["x", "y"]},
        {"name": "b"},
    ]}))
    specs = load_tool_specs(path)
    assert specs["a"] == {"required": {"x"}, "properties": {"x", "y"}}
    assert specs["b"] == {"required": set(), "properties": None}
