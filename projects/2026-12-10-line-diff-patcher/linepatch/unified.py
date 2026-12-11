"""Write and parse unified diffs (the ``diff -u`` / ``git diff`` hunk format)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Sequence

from linepatch.diff import DELETE, EQUAL, INSERT, Hunk, diff_lines, group_hunks

NO_NEWLINE = "\\ No newline at end of file"
DEV_NULL = "/dev/null"
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")


class PatchParseError(ValueError):
    """Raised for malformed patch text; carries the 1-based line number."""

    def __init__(self, lineno: int, message: str) -> None:
        super().__init__(f"line {lineno}: {message}")
        self.lineno = lineno


@dataclass
class FilePatch:
    old_path: str
    new_path: str
    hunks: list[Hunk] = field(default_factory=list)

    @property
    def is_creation(self) -> bool:
        return self.old_path == DEV_NULL

    @property
    def is_deletion(self) -> bool:
        return self.new_path == DEV_NULL

    def stats(self) -> tuple[int, int]:
        """(lines added, lines removed)."""
        added = sum(1 for h in self.hunks for tag, _ in h.lines if tag == INSERT)
        removed = sum(1 for h in self.hunks for tag, _ in h.lines if tag == DELETE)
        return added, removed


def _range(start: int, length: int) -> str:
    return str(start) if length == 1 else f"{start},{length}"


def format_hunk(hunk: Hunk) -> str:
    out = [
        f"@@ -{_range(hunk.old_start, hunk.old_len)} "
        f"+{_range(hunk.new_start, hunk.new_len)} @@\n"
    ]
    for tag, text in hunk.lines:
        if text.endswith("\n"):
            out.append(tag + text)
        else:
            out.append(tag + text + "\n" + NO_NEWLINE + "\n")
    return "".join(out)


def format_file_patch(patch: FilePatch) -> str:
    if not patch.hunks:
        return ""
    head = f"--- {patch.old_path}\n+++ {patch.new_path}\n"
    return head + "".join(format_hunk(h) for h in patch.hunks)


def unified_diff(
    a: Sequence[str],
    b: Sequence[str],
    old_path: str = "a",
    new_path: str = "b",
    context: int = 3,
) -> str:
    """Unified diff between two line lists (lines keep their terminators)."""
    hunks = group_hunks(diff_lines(a, b), context)
    return format_file_patch(FilePatch(old_path, new_path, hunks))


def _path(header: str) -> str:
    # Drop a trailing tab + timestamp as written by GNU diff.
    return header.split("\t", 1)[0].strip()


def parse_patch(text: str) -> list[FilePatch]:
    """Parse one or more file sections of a unified diff.

    Lines before a ``---`` header (``diff --git``, ``index`` and similar) are
    ignored. Hunk line counts are checked against the header.
    """
    lines = text.splitlines(keepends=True)
    patches: list[FilePatch] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.startswith("--- "):
            if line.startswith("@@"):
                raise PatchParseError(i + 1, "hunk without a file header")
            i += 1
            continue
        if i + 1 >= len(lines) or not lines[i + 1].startswith("+++ "):
            raise PatchParseError(i + 2, "expected '+++ ' after '--- '")
        current = FilePatch(_path(line[4:]), _path(lines[i + 1][4:]))
        patches.append(current)
        i += 2
        while i < len(lines) and lines[i].startswith("@@"):
            hunk, i = _parse_hunk(lines, i)
            current.hunks.append(hunk)
        if not current.hunks:
            raise PatchParseError(i, f"no hunks for {current.new_path}")
    return patches


def _parse_hunk(lines: list[str], i: int) -> tuple[Hunk, int]:
    match = _HUNK_RE.match(lines[i].rstrip("\r\n"))
    if not match:
        raise PatchParseError(i + 1, f"bad hunk header {lines[i].rstrip()!r}")
    old_start, old_len, new_start, new_len = (
        int(match.group(1)),
        int(match.group(2) or 1),
        int(match.group(3)),
        int(match.group(4) or 1),
    )
    hunk = Hunk(old_start, old_len, new_start, new_len)
    i += 1
    seen_old = seen_new = 0
    while i < len(lines) and (seen_old < old_len or seen_new < new_len):
        raw = lines[i]
        tag = raw[:1]
        if tag == "\\":
            _strip_last_newline(hunk, i)
            i += 1
            continue
        if raw in ("\n", "\r\n"):
            tag, raw = EQUAL, " " + raw  # some tools drop the space on blank context
        if tag not in (EQUAL, DELETE, INSERT):
            raise PatchParseError(i + 1, f"unexpected line in hunk: {raw.rstrip()!r}")
        hunk.lines.append((tag, raw[1:]))
        if tag != INSERT:
            seen_old += 1
        if tag != DELETE:
            seen_new += 1
        i += 1
    if seen_old != old_len or seen_new != new_len:
        raise PatchParseError(
            i,
            f"hunk counts -{old_len},+{new_len} but body has -{seen_old},+{seen_new}",
        )
    if i < len(lines) and lines[i].startswith("\\"):
        _strip_last_newline(hunk, i)
        i += 1
    return hunk, i


def _strip_last_newline(hunk: Hunk, i: int) -> None:
    if not hunk.lines:
        raise PatchParseError(i + 1, "'\\ No newline' marker before any hunk line")
    tag, text = hunk.lines[-1]
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith("\n"):
        text = text[:-1]
    hunk.lines[-1] = (tag, text)
