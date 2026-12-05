"""Reversible placeholder substitution built on the detectors.

``Redactor.redact`` swaps each detected value for a placeholder such as
``[EMAIL_1]`` and remembers the mapping in a ``Vault``. The same value always
gets the same placeholder within one vault, so the model can still tell that two
mentions refer to the same person. ``Redactor.restore`` puts the original values
back into the model's reply and reports any placeholder it does not recognise.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Iterable, Optional

from .detectors import DEFAULT_DETECTORS, Detector, Span, detect

TOKEN_RE = re.compile(r"\[([A-Z][A-Z0-9_]*?)_(\d+)\]")


def normalize(kind: str, value: str) -> str:
    """Key used to decide whether two mentions are the same value."""
    if kind == "EMAIL":
        return value.lower()
    if kind in ("CREDIT_CARD", "PHONE", "SSN"):
        return "".join(c for c in value if c.isdigit() or c == "+")
    if kind == "IBAN":
        return value.replace(" ", "").upper()
    return value


@dataclass
class Vault:
    """Two-way map between placeholders and original values."""

    by_key: dict[tuple[str, str], str] = field(default_factory=dict)
    by_token: dict[str, str] = field(default_factory=dict)
    counters: dict[str, int] = field(default_factory=dict)

    def token_for(self, kind: str, value: str) -> str:
        key = (kind, normalize(kind, value))
        token = self.by_key.get(key)
        if token is None:
            self.counters[kind] = self.counters.get(kind, 0) + 1
            token = f"[{kind}_{self.counters[kind]}]"
            self.by_key[key] = token
            self.by_token[token] = value
        return token

    def to_json(self) -> str:
        return json.dumps({"tokens": self.by_token}, indent=2, sort_keys=True)

    @classmethod
    def from_json(cls, raw: str) -> "Vault":
        vault = cls()
        for token, value in json.loads(raw)["tokens"].items():
            m = TOKEN_RE.fullmatch(token)
            if m is None:
                raise ValueError(f"not a placeholder: {token!r}")
            kind, n = m.group(1), int(m.group(2))
            vault.by_token[token] = value
            vault.by_key[(kind, normalize(kind, value))] = token
            vault.counters[kind] = max(vault.counters.get(kind, 0), n)
        return vault


@dataclass
class RedactionResult:
    text: str
    spans: list[Span]
    warnings: list[str]

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for s in self.spans:
            out[s.kind] = out.get(s.kind, 0) + 1
        return out


@dataclass
class RestoreResult:
    text: str
    restored: int
    unknown_tokens: list[str]


class Redactor:
    def __init__(self, vault: Optional[Vault] = None,
                 detectors: Iterable[Detector] = DEFAULT_DETECTORS,
                 kinds: Optional[Iterable[str]] = None):
        self.vault = vault if vault is not None else Vault()
        self.detectors = tuple(detectors)
        self.kinds = set(kinds) if kinds is not None else None

    def redact(self, text: str) -> RedactionResult:
        warnings = [
            f"input already contains placeholder-like text {m.group(0)!r}; "
            "restore() would replace it"
            for m in TOKEN_RE.finditer(text)
        ]
        spans = detect(text, self.detectors, self.kinds)
        parts: list[str] = []
        cursor = 0
        for span in spans:
            parts.append(text[cursor:span.start])
            parts.append(self.vault.token_for(span.kind, span.text))
            cursor = span.end
        parts.append(text[cursor:])
        return RedactionResult("".join(parts), spans, warnings)

    def restore(self, text: str) -> RestoreResult:
        restored = 0
        unknown: list[str] = []

        def swap(m: re.Match) -> str:
            nonlocal restored
            token = m.group(0)
            value = self.vault.by_token.get(token)
            if value is None:
                if token not in unknown:
                    unknown.append(token)
                return token
            restored += 1
            return value

        return RestoreResult(TOKEN_RE.sub(swap, text), restored, unknown)
