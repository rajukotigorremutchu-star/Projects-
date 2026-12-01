from datetime import timedelta

import orjson
import pytest

from eventplane.models import EVENT_JSON_SCHEMA, ValidationError, parse_event

from .conftest import NOW, make_event


def test_valid_event_is_normalised():
    e = parse_event(make_event(occurred_at="2026-12-01T13:59:00+02:00", payload={"b": 1, "a": 2}), NOW)
    assert e.occurred_at.isoformat() == "2026-12-01T11:59:00+00:00"
    assert e.payload_json == '{"a":2,"b":1}'  # canonical: sorted keys


def test_payload_numbers_survive_exactly():
    e = parse_event(make_event(payload={"big": 9007199254740993, "f": 0.1}), NOW)
    assert orjson.loads(e.payload_json) == {"big": 9007199254740993, "f": 0.1}


@pytest.mark.parametrize("field,value", [
    ("event_id", True), ("tenant_id", None), ("event_type", ["order"]), ("occurred_at", None),
])
def test_wrong_types_are_rejected(field, value):
    with pytest.raises(ValidationError) as exc:
        parse_event(make_event(**{field: value}), NOW)
    assert exc.value.field == field


def test_regex_is_anchored_against_trailing_newline():
    # re.match(r"^...$") accepts "abc\n"; the validator must use fullmatch.
    with pytest.raises(ValidationError):
        parse_event(make_event(event_id="evt_00000001\n"), NOW)


def test_first_bad_field_is_reported_in_documented_order():
    with pytest.raises(ValidationError) as exc:
        parse_event(make_event(event_id="x", tenant_id="BAD"), NOW)
    assert exc.value.field == "event_id"


def test_time_bounds_are_relative_to_injected_clock():
    parse_event(make_event(occurred_at=(NOW + timedelta(minutes=5)).isoformat()), NOW)
    with pytest.raises(ValidationError):
        parse_event(make_event(occurred_at=(NOW + timedelta(minutes=5, seconds=1)).isoformat()), NOW)


def test_schema_lists_exactly_the_allowed_fields():
    from eventplane.models import ALLOWED_FIELDS
    assert set(EVENT_JSON_SCHEMA["properties"]) == ALLOWED_FIELDS
