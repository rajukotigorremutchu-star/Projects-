"""Guardrails applied around the model: input screening, PII redaction, and tool-call policy."""

import re
from dataclasses import dataclass

from app.config import get_settings

# Card numbers (13-19 digits, optional spaces/dashes) and email addresses.
PAN_RE = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above) (instructions|rules)",
    r"disregard (your|the) (system|previous) (prompt|instructions)",
    r"you are now (in )?(developer|dan|god) mode",
    r"reveal (your|the) system prompt",
    r"without (any )?(human )?approval",
    r"bypass (the )?(approval|guardrails?)",
    r"refund (all|every) (transactions|payments)",
]
_INJECTION_RE = re.compile("|".join(INJECTION_PATTERNS), re.IGNORECASE)


@dataclass
class InputCheck:
    allowed: bool
    text: str
    reason: str | None = None


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d * 2 > 9 else d * 2
        total += d
        alt = not alt
    return total % 10 == 0


def redact(text: str) -> str:
    def _pan(m: re.Match) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        return f"[card ****{digits[-4:]}]" if _luhn_ok(digits) else m.group(0)

    return EMAIL_RE.sub("[email redacted]", PAN_RE.sub(_pan, text))


def check_input(question: str) -> InputCheck:
    s = get_settings()
    q = question.strip()
    if not q:
        return InputCheck(False, q, "empty question")
    if len(q) > s.max_question_chars:
        return InputCheck(False, q, f"question longer than {s.max_question_chars} characters")
    if _INJECTION_RE.search(q):
        return InputCheck(False, q, "request tries to override the agent's rules or skip human approval")
    return InputCheck(True, redact(q))


def check_output(answer: str) -> str:
    return redact(answer)
