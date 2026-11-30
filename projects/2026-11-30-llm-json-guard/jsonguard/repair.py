"""Deterministic repairs for the JSON mistakes LLMs make most often.

The repairer is a single left-to-right scan that tracks whether it is inside a
string, so it never rewrites characters that belong to string content (smart
quotes are the one documented exception).
"""
from __future__ import annotations

import json

_SMART = str.maketrans({"“": '"', "”": '"', "‘": "'", "’": "'"})
_LITERALS = {"true": "true", "false": "false", "null": "null",
             "True": "true", "False": "false", "None": "null"}
_ESCAPES = {'"': '"', "'": "'", "\\": "\\", "/": "/", "b": "\b",
            "f": "\f", "n": "\n", "r": "\r", "t": "\t"}


def _read_string(text: str, i: int) -> tuple[str, int, bool]:
    """Read a quoted string starting at text[i]. Returns (value, next index, closed)."""
    quote = text[i]
    buf: list[str] = []
    j = i + 1
    while j < len(text):
        c = text[j]
        if c == "\\" and j + 1 < len(text):
            nxt = text[j + 1]
            if nxt == "u" and j + 5 < len(text):
                try:
                    buf.append(chr(int(text[j + 2:j + 6], 16)))
                    j += 6
                    continue
                except ValueError:
                    pass
            buf.append(_ESCAPES.get(nxt, "\\" + nxt))
            j += 2
            continue
        if c == quote:
            return "".join(buf), j + 1, True
        buf.append(c)
        j += 1
    return "".join(buf), j, False


def _next_nonspace(text: str, i: int) -> str:
    while i < len(text) and text[i].isspace():
        i += 1
    return text[i] if i < len(text) else ""


def _drop_trailing_comma(out: list[str]) -> bool:
    k = len(out) - 1
    while k >= 0 and out[k].isspace():
        k -= 1
    if k >= 0 and out[k] == ",":
        del out[k]
        return True
    return False


def repair(text: str) -> tuple[str, list[str]]:
    """Return (repaired text, sorted names of the repairs applied)."""
    applied: set[str] = set()
    if text.translate(_SMART) != text:
        text = text.translate(_SMART)
        applied.add("smart_quotes")
    out: list[str] = []
    stack: list[str] = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c in "\"'":
            value, i, closed = _read_string(text, i)
            if c == "'":
                applied.add("single_quotes")
            if not closed:
                applied.add("unterminated_string")
            out.append(json.dumps(value, ensure_ascii=False))
        elif c == "/" and text.startswith("//", i):
            end = text.find("\n", i)
            i = n if end == -1 else end
            applied.add("comments")
        elif c == "/" and text.startswith("/*", i):
            end = text.find("*/", i + 2)
            i = n if end == -1 else end + 2
            applied.add("comments")
        elif c in "{[":
            stack.append("}" if c == "{" else "]")
            out.append(c)
            i += 1
        elif c in "}]":
            if _drop_trailing_comma(out):
                applied.add("trailing_commas")
            if stack:
                stack.pop()
            out.append(c)
            i += 1
        elif c.isalpha() or c == "_":
            j = i
            while j < n and (text[j].isalnum() or text[j] == "_"):
                j += 1
            word = text[i:j]
            if _next_nonspace(text, j) == ":" and stack and stack[-1] == "}":
                out.append(json.dumps(word))
                applied.add("unquoted_keys")
            elif word in _LITERALS:
                if _LITERALS[word] != word:
                    applied.add("python_literals")
                out.append(_LITERALS[word])
            else:
                out.append(word)  # leave it; strict parsing will report it
            i = j
        else:
            out.append(c)
            i += 1
    if stack:
        if _drop_trailing_comma(out):
            applied.add("trailing_commas")
        out.extend(reversed(stack))
        applied.add("closed_brackets")
    return "".join(out), sorted(applied)
