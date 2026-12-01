"""Event validation. One strict parser shared by the REST and gRPC front ends."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import orjson

EVENT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
TENANT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}$")
EVENT_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)*$")
EVENT_TYPE_MAX = 64
MAX_PAYLOAD_BYTES = 16_384
MAX_FUTURE_SKEW = timedelta(minutes=5)
MAX_AGE = timedelta(days=7)
ALLOWED_FIELDS = frozenset({"event_id", "tenant_id", "event_type", "occurred_at", "payload"})

# JSON Schema for the same contract. Used by the test generator (and as API docs);
# tests check that the schema and parse_event agree on generated cases.
EVENT_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["event_id", "tenant_id", "event_type", "occurred_at"],
    "properties": {
        "event_id": {"type": "string", "pattern": EVENT_ID_RE.pattern,
                     "description": "Idempotency key, 8-64 chars of [A-Za-z0-9_-]"},
        "tenant_id": {"type": "string", "pattern": TENANT_ID_RE.pattern,
                      "description": "Must be a registered tenant"},
        "event_type": {"type": "string", "pattern": EVENT_TYPE_RE.pattern, "maxLength": EVENT_TYPE_MAX,
                       "description": "Dotted lowercase name, e.g. order.created"},
        "occurred_at": {"type": "string", "format": "date-time",
                        "description": "RFC 3339 with timezone; at most 5 minutes in the future and 7 days in the past"},
        "payload": {"type": "object", "description": f"JSON object, at most {MAX_PAYLOAD_BYTES} bytes serialized"},
    },
}


class ValidationError(ValueError):
    def __init__(self, field: str, message: str):
        super().__init__(f"{field}: {message}")
        self.field = field
        self.message = message


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    tenant_id: str
    event_type: str
    occurred_at: datetime
    payload_json: str  # canonical JSON text (sorted keys)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "tenant_id": self.tenant_id,
            "event_type": self.event_type,
            "occurred_at": self.occurred_at.isoformat(),
            "payload": orjson.loads(self.payload_json),
        }


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _str_field(raw: dict, name: str, pattern: re.Pattern, max_len: int | None = None) -> str:
    if name not in raw:
        raise ValidationError(name, "is required")
    value = raw[name]
    if not isinstance(value, str):
        raise ValidationError(name, "must be a string")
    if max_len is not None and len(value) > max_len:
        raise ValidationError(name, f"must be at most {max_len} characters")
    if not pattern.fullmatch(value):
        raise ValidationError(name, f"must match {pattern.pattern}")
    return value


def parse_timestamp(value: Any, now: datetime) -> datetime:
    if not isinstance(value, str):
        raise ValidationError("occurred_at", "must be an RFC 3339 string")
    try:
        ts = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError("occurred_at", "is not a valid RFC 3339 timestamp") from None
    if ts.tzinfo is None:
        raise ValidationError("occurred_at", "must include a timezone offset")
    ts = ts.astimezone(timezone.utc)
    if ts > now + MAX_FUTURE_SKEW:
        raise ValidationError("occurred_at", "is more than 5 minutes in the future")
    if ts < now - MAX_AGE:
        raise ValidationError("occurred_at", "is more than 7 days in the past")
    return ts


def parse_event(raw: Any, now: datetime | None = None) -> Event:
    """Validate one event dict. Raises ValidationError naming the first bad field."""
    if not isinstance(raw, dict):
        raise ValidationError("$", "event must be a JSON object")
    extra = set(raw) - ALLOWED_FIELDS
    if extra:
        raise ValidationError(sorted(extra)[0], "is not an allowed field")
    now = now or utcnow()
    event_id = _str_field(raw, "event_id", EVENT_ID_RE)
    tenant_id = _str_field(raw, "tenant_id", TENANT_ID_RE)
    event_type = _str_field(raw, "event_type", EVENT_TYPE_RE, EVENT_TYPE_MAX)
    if "occurred_at" not in raw:
        raise ValidationError("occurred_at", "is required")
    occurred_at = parse_timestamp(raw["occurred_at"], now)
    payload = raw.get("payload", {})
    if not isinstance(payload, dict):
        raise ValidationError("payload", "must be a JSON object")
    try:
        payload_json = orjson.dumps(payload, option=orjson.OPT_SORT_KEYS).decode()
    except (TypeError, orjson.JSONEncodeError):
        raise ValidationError("payload", "is not JSON-serializable") from None
    if len(payload_json.encode()) > MAX_PAYLOAD_BYTES:
        raise ValidationError("payload", f"exceeds {MAX_PAYLOAD_BYTES} bytes")
    if "\u0000" in payload_json or "\\u0000" in payload_json:
        # PostgreSQL jsonb cannot store NUL characters.
        raise ValidationError("payload", "must not contain NUL characters")
    return Event(event_id, tenant_id, event_type, occurred_at, payload_json)
