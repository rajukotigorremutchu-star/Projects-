"""Pattern detectors for personal data in free text.

Each detector is a regular expression plus an optional validator. The validator
rejects matches that have the right shape but cannot be real values (a card
number that fails the Luhn check, an IP octet above 255, an IBAN with a bad
checksum). Overlapping matches are resolved by priority, then by length.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Iterable, Optional


@dataclass(frozen=True)
class Span:
    """One detected entity: [start, end) offsets into the source text."""

    kind: str
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class Detector:
    kind: str
    pattern: re.Pattern
    priority: int
    validator: Optional[Callable[[str], bool]] = None
    group: int = 0

    def find(self, text: str) -> Iterable[Span]:
        for m in self.pattern.finditer(text):
            value = m.group(self.group)
            if self.validator is not None and not self.validator(value):
                continue
            yield Span(self.kind, m.start(self.group), m.end(self.group), value)


def luhn_valid(value: str) -> bool:
    """Return True when the digits of ``value`` pass the Luhn checksum."""
    digits = [int(c) for c in value if c.isdigit()]
    if not 13 <= len(digits) <= 19:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def ipv4_valid(value: str) -> bool:
    parts = value.split(".")
    if len(parts) != 4:
        return False
    for p in parts:
        if len(p) > 1 and p.startswith("0"):
            return False
        if int(p) > 255:
            return False
    return True


def iban_valid(value: str) -> bool:
    """ISO 13616 mod-97 check on an IBAN with spaces removed."""
    compact = value.replace(" ", "").upper()
    if not 15 <= len(compact) <= 34:
        return False
    rearranged = compact[4:] + compact[:4]
    numeric = "".join(str(int(c, 36)) for c in rearranged)
    return int(numeric) % 97 == 1


def ssn_valid(value: str) -> bool:
    """US SSN shape rules: area not 000, 666 or 9xx; group and serial not zero."""
    area, group, serial = value.split("-")
    if area in ("000", "666") or area.startswith("9"):
        return False
    return group != "00" and serial != "0000"


def phone_valid(value: str) -> bool:
    digits = sum(c.isdigit() for c in value)
    return 10 <= digits <= 15


EMAIL = Detector(
    "EMAIL",
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
    priority=50,
)
CREDIT_CARD = Detector(
    "CREDIT_CARD",
    re.compile(r"(?<![\d-])(?:\d[ -]?){12,18}\d(?![\d-])"),
    priority=40,
    validator=luhn_valid,
)
IBAN = Detector(
    "IBAN",
    re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b"),
    priority=45,
    validator=iban_valid,
)
SSN = Detector(
    "SSN",
    re.compile(r"(?<![\d-])\d{3}-\d{2}-\d{4}(?![\d-])"),
    priority=35,
    validator=ssn_valid,
)
IPV4 = Detector(
    "IPV4",
    re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])"),
    priority=30,
    validator=ipv4_valid,
)
PHONE = Detector(
    "PHONE",
    re.compile(r"(?<![\w+])(?:\+\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?)?\d{2,4}(?:[ .-]\d{2,4}){1,4}(?![\w])"),
    priority=20,
    validator=phone_valid,
)

DEFAULT_DETECTORS: tuple[Detector, ...] = (EMAIL, IBAN, CREDIT_CARD, SSN, IPV4, PHONE)


def detect(text: str, detectors: Iterable[Detector] = DEFAULT_DETECTORS,
           kinds: Optional[Iterable[str]] = None) -> list[Span]:
    """Return non-overlapping spans sorted by start offset.

    When two candidates overlap, the higher-priority detector wins; ties go to the
    longer match, then the earlier one.
    """
    wanted = set(kinds) if kinds is not None else None
    ranked: list[tuple[int, Span]] = []
    for det in detectors:
        if wanted is not None and det.kind not in wanted:
            continue
        for span in det.find(text):
            ranked.append((det.priority, span))
    ranked.sort(key=lambda ps: (-ps[0], -(ps[1].end - ps[1].start), ps[1].start))

    chosen: list[Span] = []
    for _, span in ranked:
        if any(span.start < c.end and c.start < span.end for c in chosen):
            continue
        chosen.append(span)
    return sorted(chosen, key=lambda s: s.start)
