"""AI-assisted test generation for the event contract.

Two generators produce the same thing: a list of JSON test cases
    {"name", "event", "expect_valid", "expect_field", "rationale", "source"}
that tests/test_generated_cases.py replays against the validator, the REST API
and the gRPC service.

* schema  - deterministic boundary values derived from EVENT_JSON_SCHEMA (no network).
* claude  - asks Claude to read the schema and write adversarial cases
            (needs ANTHROPIC_API_KEY or another Anthropic credential).

Generated cases are never trusted blindly. `triage` runs every case through the
real validator: cases whose expectation matches are accepted into the suite;
cases that disagree go to a review file, because either the model guessed wrong
or it found a real gap in the validator. A person decides which.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from .models import (EVENT_JSON_SCHEMA, EVENT_TYPE_MAX, MAX_PAYLOAD_BYTES, ValidationError, parse_event)

# Cases are written relative to this fixed clock so they are reproducible.
REFERENCE_NOW = datetime(2026, 12, 1, 12, 0, 0, tzinfo=timezone.utc)
KNOWN_TENANT = "acme"

CASE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["cases"],
    "properties": {
        "cases": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "event_json", "expect_valid", "expect_field", "rationale"],
                "properties": {
                    "name": {"type": "string"},
                    "event_json": {"type": "string", "description": "the request body, as JSON text"},
                    "expect_valid": {"type": "boolean"},
                    "expect_field": {"type": "string",
                                     "description": "field named in the error when invalid; empty when valid"},
                    "rationale": {"type": "string"},
                },
            },
        }
    },
}


def _base(**over: Any) -> dict[str, Any]:
    e = {"event_id": "evt_00000001", "tenant_id": KNOWN_TENANT, "event_type": "order.created",
         "occurred_at": (REFERENCE_NOW - timedelta(minutes=1)).isoformat(),
         "payload": {"user_id": "u1", "amount_cents": 1999}}
    e.update(over)
    return {k: v for k, v in e.items() if v is not _DROP}


_DROP = object()


def _case(name: str, event: Any, valid: bool, field: str = "", why: str = "") -> dict[str, Any]:
    return {"name": name, "event": event, "expect_valid": valid, "expect_field": field,
            "rationale": why, "source": "schema"}


def schema_cases() -> list[dict[str, Any]]:
    """Boundary-value cases derived from the schema's patterns, lengths and limits."""
    now = REFERENCE_NOW
    big = "x" * (MAX_PAYLOAD_BYTES - len('{"blob":""}'))
    c = [
        _case("baseline_valid", _base(), True, why="all required fields, sane values"),
        _case("payload_optional", _base(payload=_DROP), True, why="payload is not required"),
        _case("empty_payload", _base(payload={}), True),
        _case("nested_payload", _base(payload={"a": {"b": [1, 2, {"c": None}]}}), True),
        _case("payload_at_limit", _base(payload={"blob": big}), True, why="exactly MAX_PAYLOAD_BYTES"),
        _case("payload_over_limit", _base(payload={"blob": big + "x"}), False, "payload"),
        _case("payload_list", _base(payload=[1, 2]), False, "payload", "must be an object"),
        _case("payload_string", _base(payload="{}"), False, "payload"),
        _case("payload_nul", _base(payload={"s": "a\u0000b"}), False, "payload", "jsonb rejects NUL"),
        _case("event_id_min_len", _base(event_id="a" * 8), True),
        _case("event_id_too_short", _base(event_id="a" * 7), False, "event_id"),
        _case("event_id_max_len", _base(event_id="a" * 64), True),
        _case("event_id_too_long", _base(event_id="a" * 65), False, "event_id"),
        _case("event_id_bad_char", _base(event_id="evt/0000001"), False, "event_id"),
        _case("event_id_unicode", _base(event_id="évt_000001"), False, "event_id"),
        _case("event_id_trailing_newline", _base(event_id="evt_0000001\n"), False, "event_id",
              "Python's $ matches before a trailing newline"),
        _case("event_id_number", _base(event_id=12345678), False, "event_id"),
        _case("event_id_missing", _base(event_id=_DROP), False, "event_id"),
        _case("tenant_uppercase", _base(tenant_id="Acme"), False, "tenant_id"),
        _case("tenant_too_long", _base(tenant_id="a" * 64), False, "tenant_id"),
        _case("tenant_max_len", _base(tenant_id="a" * 63), True, why="valid shape; existence is checked by the service"),
        _case("event_type_single_segment", _base(event_type="signup"), True),
        _case("event_type_max_len", _base(event_type="a" * EVENT_TYPE_MAX), True),
        _case("event_type_too_long", _base(event_type="a" * (EVENT_TYPE_MAX + 1)), False, "event_type"),
        _case("event_type_double_dot", _base(event_type="order..created"), False, "event_type"),
        _case("event_type_leading_digit", _base(event_type="1order"), False, "event_type"),
        _case("event_type_trailing_dot", _base(event_type="order."), False, "event_type"),
        _case("occurred_at_zulu", _base(occurred_at="2026-12-01T11:59:00Z"), True),
        _case("occurred_at_offset", _base(occurred_at="2026-12-01T13:59:00+02:00"), True),
        _case("occurred_at_naive", _base(occurred_at="2026-12-01T11:59:00"), False, "occurred_at"),
        _case("occurred_at_garbage", _base(occurred_at="yesterday"), False, "occurred_at"),
        _case("occurred_at_epoch_number", _base(occurred_at=1764590340), False, "occurred_at"),
        _case("occurred_at_future_ok", _base(occurred_at=(now + timedelta(minutes=4)).isoformat()), True),
        _case("occurred_at_future_too_far", _base(occurred_at=(now + timedelta(minutes=6)).isoformat()), False, "occurred_at"),
        _case("occurred_at_old_ok", _base(occurred_at=(now - timedelta(days=6, hours=23)).isoformat()), True),
        _case("occurred_at_too_old", _base(occurred_at=(now - timedelta(days=7, minutes=1)).isoformat()), False, "occurred_at"),
        _case("occurred_at_missing", _base(occurred_at=_DROP), False, "occurred_at"),
        _case("unknown_field", _base(source="web"), False, "source", "schema has additionalProperties: false"),
        _case("not_an_object", ["evt"], False, "$"),
    ]
    return c


def _prompt(n: int) -> str:
    return (
        "You are writing test cases for an event ingestion API. Each case is one JSON request body "
        "and whether the server's validator should accept it.\n\n"
        f"JSON Schema of the event:\n{json.dumps(EVENT_JSON_SCHEMA, indent=2)}\n\n"
        "Additional rules enforced by the validator:\n"
        f"- 'now' is {REFERENCE_NOW.isoformat()} for these tests.\n"
        f"- tenant '{KNOWN_TENANT}' is registered; use it unless a case is about tenant_id format.\n"
        "- payload must not contain NUL characters (PostgreSQL jsonb).\n"
        "- the first invalid field is reported, checked in this order: unknown fields, event_id, tenant_id, "
        "event_type, occurred_at, payload.\n\n"
        f"Write {n} cases that are most likely to expose bugs: boundary lengths, Unicode look-alikes, "
        "regex anchoring, timezone edge cases, type confusion (numbers, booleans, null, arrays), "
        "duplicate keys, very deep or large payloads. Put the exact request body in event_json. "
        "For invalid cases set expect_field to the field the error should name ('$' if the body is not an object); "
        "for valid cases set it to an empty string."
    )


def claude_cases(n: int = 25, model: str = "claude-opus-5-5", client=None) -> list[dict[str, Any]]:
    """Ask Claude for cases. Structured outputs guarantee the reply parses against CASE_SCHEMA."""
    import anthropic
    client = client or anthropic.Anthropic()
    response = client.beta.messages.create(
        model=model,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # retry on another model if this one declines
        output_config={"effort": "high", "format": {"type": "json_schema", "schema": CASE_SCHEMA}},
        messages=[{"role": "user", "content": _prompt(n)}],
    )
    if response.stop_reason == "refusal":
        raise RuntimeError("the model declined to generate test cases")
    if response.stop_reason == "max_tokens":
        raise RuntimeError("response was cut off at max_tokens; ask for fewer cases")
    text = next(b.text for b in response.content if b.type == "text")
    out = []
    for c in json.loads(text)["cases"]:
        try:
            event = json.loads(c["event_json"])
        except json.JSONDecodeError:
            continue  # not a JSON body; the REST layer's 400 path is tested separately
        out.append({"name": c["name"], "event": event, "expect_valid": c["expect_valid"],
                    "expect_field": c["expect_field"], "rationale": c["rationale"], "source": model})
    return out


def actual_outcome(event: Any) -> tuple[bool, str]:
    try:
        parse_event(event, now=REFERENCE_NOW)
        return True, ""
    except ValidationError as exc:
        return False, exc.field


def triage(cases: list[dict[str, Any]]) -> tuple[list[dict], list[dict]]:
    """Split cases into (accepted, needs_review) by running them through the validator."""
    accepted, review = [], []
    seen = set()
    for c in cases:
        key = json.dumps(c["event"], sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        ok, field = actual_outcome(c["event"])
        agrees = ok == c["expect_valid"] and (ok or field == c["expect_field"])
        if agrees:
            accepted.append(c)
        else:
            review.append({**c, "actual_valid": ok, "actual_field": field})
    return accepted, review


def write_cases(path: str, cases: list[dict], review_path: str | None = None, review: list[dict] | None = None) -> None:
    with open(path, "w") as f:
        json.dump({"reference_now": REFERENCE_NOW.isoformat(), "known_tenant": KNOWN_TENANT,
                   "cases": cases}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    if review_path is not None:
        with open(review_path, "w") as f:
            json.dump({"cases": review or []}, f, indent=1, ensure_ascii=False)
            f.write("\n")
