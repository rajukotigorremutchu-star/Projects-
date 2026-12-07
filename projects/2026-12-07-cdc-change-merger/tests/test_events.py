import json

import pytest

from cdcmerge.events import make_key, parse_event, parse_lines, sort_key

KEYS = ["id"]


def line(**kw):
    return json.dumps(kw)


def test_parses_create_and_derives_key_from_after():
    ev = parse_event({"lsn": 5, "op": "c", "after": {"id": 7, "x": 1}}, KEYS)
    assert ev.key == ("7",)
    assert ev.key_values == {"id": 7}
    assert not ev.is_delete


def test_delete_takes_key_from_key_object():
    ev = parse_event({"lsn": 5, "op": "d", "key": {"id": 3}, "after": None}, KEYS)
    assert ev.key == ("3",) and ev.is_delete


@pytest.mark.parametrize(
    "obj, message",
    [
        ({"lsn": 1, "op": "z", "after": {"id": 1}}, "unknown op"),
        ({"lsn": -1, "op": "c", "after": {"id": 1}}, "lsn"),
        ({"lsn": True, "op": "c", "after": {"id": 1}}, "lsn"),
        ({"lsn": 1, "op": "u", "after": None, "key": {"id": 1}}, "requires an 'after'"),
        ({"lsn": 1, "op": "d", "key": {"id": 1}, "after": {"id": 1}}, "after = null"),
        ({"lsn": 1, "op": "c", "after": {"x": 1}}, "missing key column"),
        ({"lsn": 1, "op": "u", "key": {"id": 1}, "after": {"id": 2}}, "does not match"),
        ({"lsn": 1, "op": "c", "after": {"id": 1}, "ts_ms": "now"}, "ts_ms"),
    ],
)
def test_invalid_events_raise(obj, message):
    with pytest.raises(ValueError, match=message):
        parse_event(obj, KEYS)


def test_parse_lines_collects_rejects_and_skips_blanks():
    lines = [
        line(lsn=1, op="c", after={"id": 1}),
        "",
        "{not json",
        line(lsn=2, op="q", after={"id": 1}),
        line(lsn=3, op="d", key={"id": 1}),
    ]
    result = parse_lines(lines, KEYS)
    assert [e.lsn for e in result.events] == [1, 3]
    assert [r.line for r in result.rejects] == [3, 4]
    assert result.rejects[0].reason.startswith("invalid JSON")


def test_composite_keys_and_natural_sort():
    assert make_key({"a": 1, "b": "x"}, ["a", "b"]) == ("1", "x")
    keys = [("10",), ("2",), ("b",), ("a",)]
    assert sorted(keys, key=sort_key) == [("2",), ("10",), ("a",), ("b",)]
