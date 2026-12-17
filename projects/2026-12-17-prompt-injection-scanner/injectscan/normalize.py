"""Text normalization that undoes common obfuscation while keeping offsets to the original.

Attackers hide instructions from naive keyword filters with tricks a model still reads:
zero-width characters inside words ("ig\u200bnore"), full-width or Cyrillic look-alike
letters, invisible Unicode tag characters that spell out ASCII, and base64 blobs.
``normalize`` folds those back into plain lowercase text and keeps, for every character
of the result, the index of the original character it came from, so findings can be
reported against the text the user actually supplied.
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass, field

# Characters that render as nothing (or only change direction) but survive copy/paste.
INVISIBLE = frozenset(
    [0x00AD, 0x034F, 0x061C, 0x180E, 0xFEFF]
    + list(range(0x200B, 0x2010))  # zero-width space/joiners, LRM, RLM
    + list(range(0x202A, 0x202F))  # bidi embeddings and overrides
    + list(range(0x2060, 0x2065))  # word joiner, invisible operators
    + list(range(0x2066, 0x206A))  # bidi isolates
)

# Unicode "tag" block: U+E0020..U+E007E mirror printable ASCII and are invisible.
TAG_START, TAG_END = 0xE0000, 0xE007F

# A small, deliberate subset of confusables: Cyrillic and Greek letters that look like
# Latin ones in common fonts. NFKC already handles full-width and mathematical letters.
CONFUSABLES = {
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "у": "y", "х": "x",
    "і": "i", "ј": "j", "ѕ": "s", "һ": "h", "ԁ": "d", "ԛ": "q", "ԝ": "w",
    "А": "a", "В": "b", "Е": "e", "К": "k", "М": "m", "Н": "h", "О": "o",
    "Р": "p", "С": "c", "Т": "t", "Х": "x", "І": "i", "Ѕ": "s",
    "α": "a", "ο": "o", "ρ": "p", "ν": "v", "ι": "i", "κ": "k", "τ": "t",
    "Α": "a", "Β": "b", "Ε": "e", "Ι": "i", "Κ": "k", "Μ": "m", "Ν": "n",
    "Ο": "o", "Ρ": "p", "Τ": "t", "Χ": "x", "Υ": "y", "Ζ": "z",
}

_BASE64_RE = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{20,}={0,2}(?![A-Za-z0-9+/=])")


@dataclass
class Normalized:
    """Folded text plus a map from each folded character back to the original index."""

    text: str
    offsets: list[int]
    invisible: list[int] = field(default_factory=list)  # original indexes of hidden chars
    confusables: int = 0  # how many look-alike letters were mapped
    tag_text: str = ""  # ASCII smuggled in Unicode tag characters

    def original_span(self, start: int, end: int) -> tuple[int, int]:
        """Map a half-open span of the normalized text to the original text."""
        if not self.offsets or start >= end:
            return (0, 0)
        return (self.offsets[start], self.offsets[end - 1] + 1)


def normalize(text: str) -> Normalized:
    """Fold ``text`` for matching: drop invisibles, NFKC, map confusables, lowercase,
    and collapse whitespace runs to one space."""
    out: list[str] = []
    offsets: list[int] = []
    invisible: list[int] = []
    tags: list[str] = []
    confusables = 0
    for i, ch in enumerate(text):
        cp = ord(ch)
        if cp in INVISIBLE:
            invisible.append(i)
            continue
        if TAG_START <= cp <= TAG_END:
            invisible.append(i)
            if 0xE0020 <= cp <= 0xE007E:
                tags.append(chr(cp - 0xE0000))
            continue
        for folded in unicodedata.normalize("NFKC", ch):
            if folded in CONFUSABLES:
                folded = CONFUSABLES[folded]
                confusables += 1
            for low in folded.lower():
                if low.isspace():
                    if out and out[-1] == " ":
                        continue
                    low = " "
                out.append(low)
                offsets.append(i)
    return Normalized("".join(out), offsets, invisible, confusables, "".join(tags))


@dataclass(frozen=True)
class EncodedSegment:
    start: int
    end: int
    decoded: str


def _mostly_printable(s: str) -> bool:
    if not s:
        return False
    good = sum(1 for c in s if c.isprintable() or c in "\n\t")
    return good / len(s) >= 0.9


def find_base64(text: str, min_len: int = 20) -> list[EncodedSegment]:
    """Find base64 runs of at least ``min_len`` chars that decode to readable UTF-8 text."""
    found: list[EncodedSegment] = []
    for m in _BASE64_RE.finditer(text):
        token = m.group(0)
        if len(token) < min_len:
            continue
        padded = token + "=" * (-len(token) % 4)
        try:
            decoded = base64.b64decode(padded, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            continue
        if _mostly_printable(decoded) and any(c.isalpha() for c in decoded):
            found.append(EncodedSegment(m.start(), m.end(), decoded))
    return found
