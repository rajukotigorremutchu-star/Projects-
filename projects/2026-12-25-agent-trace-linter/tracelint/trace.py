"""Trace events and loading.

A trace file is JSON Lines, one event per line. Every event has ``run_id``,
``seq`` (an integer that orders events inside a run) and ``type``:

* ``user``        ``content``
* ``assistant``   ``content`` (optional), ``tokens_in``, ``tokens_out``, ``model`` (optional)
* ``tool_call``   ``call_id``, ``tool``, ``args`` (object)
* ``tool_result`` ``call_id``, ``ok`` (bool), ``content`` or ``error``
* ``final``       ``content``

Malformed lines do not abort loading: they are returned as ``LoadError``
records with their line number so the linter can report them next to the
findings for well-formed runs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

EVENT_TYPES = ("user", "assistant", "tool_call", "tool_result", "final")
REQUIRED_FIELDS = {
    "user": (),
    "assistant": (),
    "tool_call": ("call_id", "tool"),
    "tool_result": ("call_id", "ok"),
    "final": (),
}


@dataclass(frozen=True)
class Event:
    run_id: str
    seq: int
    type: str
    line: int
    data: dict[str, Any] = field(default_factory=dict, compare=False)

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)


@dataclass(frozen=True)
class LoadError:
    line: int
    message: str


@dataclass
class Run:
    run_id: str
    events: list[Event]

    @property
    def tool_calls(self) -> list[Event]:
        return [e for e in self.events if e.type == "tool_call"]

    @property
    def tool_results(self) -> list[Event]:
        return [e for e in self.events if e.type == "tool_result"]


def canonical_args(args: Any) -> str:
    """Stable string for tool arguments: key order and whitespace do not matter."""
    return json.dumps(args, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def parse_event(obj: Any, line: int) -> Event:
    """Validate one decoded JSON value; raise ``ValueError`` with a reason."""
    if not isinstance(obj, dict):
        raise ValueError("event must be a JSON object")
    run_id = obj.get("run_id")
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("missing or empty 'run_id'")
    seq = obj.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool):
        raise ValueError("'seq' must be an integer")
    etype = obj.get("type")
    if etype not in EVENT_TYPES:
        raise ValueError(f"unknown event type {etype!r}")
    for name in REQUIRED_FIELDS[etype]:
        if name not in obj:
            raise ValueError(f"{etype} event missing {name!r}")
    if etype == "tool_call" and not isinstance(obj.get("args", {}), dict):
        raise ValueError("tool_call 'args' must be an object")
    if etype == "tool_result" and not isinstance(obj["ok"], bool):
        raise ValueError("tool_result 'ok' must be true or false")
    for name in ("tokens_in", "tokens_out"):
        value = obj.get(name, 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"{name!r} must be a non-negative integer")
    return Event(run_id=run_id, seq=seq, type=etype, line=line, data=obj)


def parse_lines(lines: Iterable[str]) -> tuple[list[Run], list[LoadError]]:
    """Parse JSONL text into runs (ordered by first appearance) and load errors."""
    by_run: dict[str, list[Event]] = {}
    errors: list[LoadError] = []
    seen: set[tuple[str, int]] = set()
    for number, raw in enumerate(lines, start=1):
        text = raw.strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            errors.append(LoadError(number, f"invalid JSON: {exc.msg}"))
            continue
        try:
            event = parse_event(obj, number)
        except ValueError as exc:
            errors.append(LoadError(number, str(exc)))
            continue
        key = (event.run_id, event.seq)
        if key in seen:
            errors.append(LoadError(number, f"duplicate seq {event.seq} in run {event.run_id!r}"))
            continue
        seen.add(key)
        by_run.setdefault(event.run_id, []).append(event)
    runs = [Run(run_id, sorted(events, key=lambda e: e.seq)) for run_id, events in by_run.items()]
    return runs, errors


def load_traces(path: str | Path) -> tuple[list[Run], list[LoadError]]:
    with open(path, encoding="utf-8") as handle:
        return parse_lines(handle)


def load_tool_specs(path: str | Path) -> dict[str, dict[str, Any]]:
    """Load ``{"tools": [{"name", "required": [...], "properties": [...]}]}``.

    Returns a mapping of tool name to ``{"required": set, "properties": set | None}``.
    ``properties`` of ``None`` means any argument name is accepted.
    """
    with open(path, encoding="utf-8") as handle:
        doc = json.load(handle)
    specs: dict[str, dict[str, Any]] = {}
    for tool in doc.get("tools", []):
        name = tool["name"]
        props = tool.get("properties")
        specs[name] = {
            "required": set(tool.get("required", [])),
            "properties": set(props) if props is not None else None,
        }
    return specs
