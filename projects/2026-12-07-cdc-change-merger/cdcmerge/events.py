"""Change event model and JSONL parsing.

Events follow a simplified Debezium-style envelope, one JSON object per line::

    {"lsn": 1042, "op": "u", "ts_ms": 1765000000000,
     "key": {"customer_id": 7},
     "before": {...} | null,
     "after":  {...} | null}

``op`` is one of ``c`` (create), ``u`` (update), ``d`` (delete) or ``r`` (snapshot
read, treated like an upsert). ``lsn`` is the source log sequence number and defines
the total order of changes; ``ts_ms`` is informational only, because wall-clock
timestamps from different source threads are not reliably ordered.

Malformed lines do not abort parsing. They are collected as :class:`Reject` records
with their line number so a pipeline can quarantine them and keep going.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Iterable

OPS = {"c", "u", "d", "r"}
Key = tuple


@dataclass(frozen=True)
class ChangeEvent:
    lsn: int
    op: str
    key: Key
    before: dict | None = None
    after: dict | None = None
    ts_ms: int | None = None
    line: int = 0
    key_values: dict = field(default_factory=dict, compare=False)

    @property
    def is_delete(self) -> bool:
        return self.op == "d"


@dataclass(frozen=True)
class Reject:
    line: int
    reason: str
    raw: str


@dataclass
class ParseResult:
    events: list[ChangeEvent] = field(default_factory=list)
    rejects: list[Reject] = field(default_factory=list)


def make_key(values: dict, key_columns: list[str]) -> Key:
    """Build a hashable key; values are stringified so 7 and "7" collide on purpose
    (CSV snapshots carry no types, JSON events do)."""
    missing = [c for c in key_columns if values.get(c) is None]
    if missing:
        raise ValueError(f"missing key column(s): {', '.join(missing)}")
    return tuple(str(values[c]) for c in key_columns)


def sort_key(key: Key) -> tuple:
    """Natural ordering for output: numeric parts compare as numbers (2 < 10)."""
    return tuple((0, int(p), "") if p.lstrip("-").isdigit() else (1, 0, p) for p in key)


def parse_event(obj: dict, key_columns: list[str], line: int = 0) -> ChangeEvent:
    """Validate one decoded JSON object and turn it into a ChangeEvent."""
    if not isinstance(obj, dict):
        raise ValueError("event is not a JSON object")
    op = obj.get("op")
    if op not in OPS:
        raise ValueError(f"unknown op {op!r}")
    lsn = obj.get("lsn")
    if isinstance(lsn, bool) or not isinstance(lsn, int) or lsn < 0:
        raise ValueError(f"lsn must be a non-negative integer, got {lsn!r}")
    before, after = obj.get("before"), obj.get("after")
    for name, val in (("before", before), ("after", after)):
        if val is not None and not isinstance(val, dict):
            raise ValueError(f"{name} must be an object or null")
    if op == "d":
        if after is not None:
            raise ValueError("delete event must have after = null")
    elif after is None:
        raise ValueError(f"op {op!r} requires an 'after' image")

    key_src = obj.get("key")
    if key_src is None:
        key_src = after if after is not None else before
    if not isinstance(key_src, dict):
        raise ValueError("cannot determine key: no 'key', 'after' or 'before' object")
    key = make_key(key_src, key_columns)
    if after is not None and make_key(after, key_columns) != key:
        raise ValueError("key in 'after' image does not match event key")

    ts = obj.get("ts_ms")
    if ts is not None and (isinstance(ts, bool) or not isinstance(ts, int)):
        raise ValueError("ts_ms must be an integer when present")
    key_values = {c: key_src[c] for c in key_columns}
    return ChangeEvent(lsn=lsn, op=op, key=key, before=before, after=after, ts_ms=ts,
                       line=line, key_values=key_values)


def parse_lines(lines: Iterable[str], key_columns: list[str]) -> ParseResult:
    """Parse JSONL text. Blank lines are skipped; bad lines become rejects."""
    result = ParseResult()
    for n, raw in enumerate(lines, start=1):
        text = raw.strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
            result.events.append(parse_event(obj, key_columns, line=n))
        except json.JSONDecodeError as exc:
            result.rejects.append(Reject(n, f"invalid JSON: {exc.msg}", text))
        except ValueError as exc:
            result.rejects.append(Reject(n, str(exc), text))
    return result


def read_events(path, key_columns: list[str]) -> ParseResult:
    with open(path, encoding="utf-8") as fh:
        return parse_lines(fh, key_columns)
