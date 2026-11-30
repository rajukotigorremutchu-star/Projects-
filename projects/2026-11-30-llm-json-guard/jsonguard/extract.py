"""Find the JSON value inside a model reply that may contain prose and code fences."""
from __future__ import annotations

import re

_FENCE = re.compile(r"```[A-Za-z]*[ \t]*\n(.*?)```", re.S)
_OPEN_FENCE = re.compile(r"```[A-Za-z]*[ \t]*\n")


def matching_end(text: str, start: int) -> int | None:
    """Index of the bracket closing the one at ``start``, or None if never closed.

    String-aware for both quote styles, so brackets inside strings are ignored.
    """
    depth = 0
    quote = None
    i = start
    while i < len(text):
        c = text[i]
        if quote:
            if c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c in "{[":
            depth += 1
        elif c in "}]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return None


def extract_candidate(text: str) -> tuple[str | None, list[str]]:
    """Return (candidate JSON text or None, notes about what was stripped)."""
    notes: list[str] = []
    m = _FENCE.search(text)
    if m:
        if text[:m.start()].strip() or text[m.end():].strip():
            notes.append("surrounding_text")
        text = m.group(1)
        notes.append("code_fence")
    else:
        m = _OPEN_FENCE.search(text)
        if m:  # truncated reply: fence opened but never closed
            text = text[m.end():]
            notes.append("code_fence")
    starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
    if not starts:
        return None, notes
    start = min(starts)
    end = matching_end(text, start)
    candidate = text[start:] if end is None else text[start:end + 1]
    if text[:start].strip() or (end is not None and text[end + 1:].strip()):
        notes.append("surrounding_text")
    return candidate.strip(), sorted(set(notes))
