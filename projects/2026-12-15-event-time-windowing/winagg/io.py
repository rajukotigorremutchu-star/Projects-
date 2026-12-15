"""Reading events from JSON Lines and parsing durations and timestamps."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone

from winagg.engine import Event

_DURATION = re.compile(r"^(\d+)([smhd]?)$")
_UNIT_SECONDS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_duration(text: str | int) -> int:
    """'90', '90s', '5m', '2h', '1d' -> seconds."""
    if isinstance(text, int):
        return text
    match = _DURATION.match(str(text).strip())
    if not match:
        raise ValueError(f"invalid duration {text!r}; use e.g. 30s, 5m, 1h, 1d")
    return int(match.group(1)) * _UNIT_SECONDS[match.group(2)]


def parse_timestamp(value) -> int:
    """Epoch seconds (int, or integral float) or ISO-8601 with an explicit offset."""
    if isinstance(value, bool):
        raise ValueError("timestamp must be a number or ISO-8601 string, not a boolean")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not value.is_integer():
            raise ValueError("fractional seconds are not supported")
        return int(value)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            raise ValueError(f"unparseable timestamp {value!r}") from None
        if parsed.tzinfo is None:
            raise ValueError(f"timestamp {value!r} has no UTC offset")
        if parsed.microsecond:
            raise ValueError("fractional seconds are not supported")
        return int(parsed.timestamp())
    raise ValueError(f"timestamp must be a number or string, got {type(value).__name__}")


def format_timestamp(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class Reject:
    line: int
    reason: str
    raw: str


def read_events(lines, time_field="ts", key_field="key", value_field="value"):
    """Parse JSON Lines into (events, rejects). Blank lines are skipped."""
    events: list[Event] = []
    rejects: list[Reject] = []
    for number, raw in enumerate(lines, start=1):
        raw = raw.rstrip("\n")
        if not raw.strip():
            continue
        try:
            record = json.loads(raw)
            if not isinstance(record, dict):
                raise ValueError("line is not a JSON object")
            for name in (time_field, key_field, value_field):
                if name not in record:
                    raise ValueError(f"missing field {name!r}")
            ts = parse_timestamp(record[time_field])
            key = record[key_field]
            if not isinstance(key, str) or not key:
                raise ValueError(f"{key_field!r} must be a non-empty string")
            value = record[value_field]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{value_field!r} must be a number")
            if not math.isfinite(value):
                raise ValueError(f"{value_field!r} must be finite")
        except json.JSONDecodeError as exc:
            rejects.append(Reject(number, f"invalid JSON: {exc.msg}", raw))
            continue
        except ValueError as exc:
            rejects.append(Reject(number, str(exc), raw))
            continue
        events.append(Event(ts=ts, key=key, value=value))
    return events, rejects
