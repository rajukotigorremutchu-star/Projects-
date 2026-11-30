"""Parse a model reply into JSON, validate it, and re-ask with feedback when it fails."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Callable

from .extract import extract_candidate
from .repair import repair
from .schema import check_schema, validate


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-standard JSON constant {name}")


def _strict_loads(text: str) -> Any:
    return json.loads(text, parse_constant=_reject_constant)


@dataclass
class ParseResult:
    ok: bool
    value: Any = None
    strict: bool = False          # the whole reply was valid JSON as-is
    repairs: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "strict": self.strict, "repairs": self.repairs,
                "error": self.error, "value": self.value}


def parse_llm_json(text: str) -> ParseResult:
    """Strict parse first; otherwise extract, repair and parse again."""
    try:
        return ParseResult(ok=True, value=_strict_loads(text), strict=True)
    except ValueError:
        pass
    candidate, notes = extract_candidate(text)
    if candidate is None:
        return ParseResult(ok=False, repairs=notes, error="no JSON object or array found")
    try:
        return ParseResult(ok=True, value=_strict_loads(candidate), repairs=notes)
    except ValueError:
        pass
    fixed, applied = repair(candidate)
    repairs = sorted(set(notes) | set(applied))
    try:
        return ParseResult(ok=True, value=_strict_loads(fixed), repairs=repairs)
    except ValueError as e:
        return ParseResult(ok=False, repairs=repairs, error=f"unparseable after repair: {e}")


def check_reply(text: str, schema: dict) -> tuple[ParseResult, list[str]]:
    parsed = parse_llm_json(text)
    if not parsed.ok:
        return parsed, [parsed.error or "unparseable"]
    return parsed, validate(parsed.value, schema)


def feedback_prompt(prompt: str, schema: dict, errors: list[str]) -> str:
    lines = "\n".join(f"- {e}" for e in errors)
    return (f"{prompt}\n\nYour previous reply was rejected:\n{lines}\n"
            f"Reply with only a JSON value matching this schema:\n"
            f"{json.dumps(schema, sort_keys=True)}")


@dataclass
class Attempt:
    number: int
    prompt: str
    reply: str
    repairs: list[str]
    errors: list[str]


@dataclass
class GuardResult:
    ok: bool
    value: Any
    attempts: list[Attempt]

    def to_dict(self) -> dict:
        return {"ok": self.ok, "value": self.value, "attempts": [
            {"number": a.number, "repairs": a.repairs, "errors": a.errors}
            for a in self.attempts]}


def generate(model: Callable[[str], str], prompt: str, schema: dict,
             max_attempts: int = 3) -> GuardResult:
    """Call ``model`` until its reply parses and validates, up to ``max_attempts``."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    check_schema(schema)
    attempts: list[Attempt] = []
    current = prompt
    for number in range(1, max_attempts + 1):
        reply = model(current)
        parsed, errors = check_reply(reply, schema)
        attempts.append(Attempt(number, current, reply, parsed.repairs, errors))
        if not errors:
            return GuardResult(True, parsed.value, attempts)
        current = feedback_prompt(prompt, schema, errors)
    return GuardResult(False, None, attempts)


class ScriptedModel:
    """Deterministic stand-in for an LLM: returns canned replies in order."""

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if len(self.prompts) > len(self.replies):
            raise RuntimeError("ScriptedModel ran out of replies")
        return self.replies[len(self.prompts) - 1]
