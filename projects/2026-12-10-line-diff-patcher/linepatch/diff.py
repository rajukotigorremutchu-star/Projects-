"""Myers O(ND) line diff and grouping of edits into hunks with context.

Lines are compared *with* their line terminators (``str.splitlines(keepends=True)``),
so ``"x"`` and ``"x\\n"`` are different lines. That is what makes a missing
newline at end of file show up as a real change.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

EQUAL, DELETE, INSERT = " ", "-", "+"


@dataclass(frozen=True)
class Edit:
    """One line of an edit script.

    ``a_index`` / ``b_index`` are 0-based positions in the old / new sequence;
    the one that does not apply (``b_index`` for a delete, ``a_index`` for an
    insert) holds the position the edit sits *before* in that sequence.
    """

    tag: str
    a_index: int
    b_index: int
    line: str


@dataclass
class Hunk:
    """A contiguous block of changes plus surrounding context lines.

    ``old_start`` / ``new_start`` are 1-based as in unified diff headers. When a
    side has zero lines, its start is the line *after which* the change sits
    (0 means "at the top"), matching GNU diff.
    """

    old_start: int
    old_len: int
    new_start: int
    new_len: int
    lines: list[tuple[str, str]] = field(default_factory=list)

    def old_lines(self) -> list[str]:
        return [text for tag, text in self.lines if tag != INSERT]

    def new_lines(self) -> list[str]:
        return [text for tag, text in self.lines if tag != DELETE]

    def reversed(self) -> "Hunk":
        swap = {DELETE: INSERT, INSERT: DELETE, EQUAL: EQUAL}
        return Hunk(
            self.new_start,
            self.new_len,
            self.old_start,
            self.old_len,
            [(swap[tag], text) for tag, text in self.lines],
        )


def split_lines(text: str) -> list[str]:
    """Split text into lines, keeping terminators (``\\n``, ``\\r\\n``)."""
    return text.splitlines(keepends=True)


def _myers_middle(a: Sequence[str], b: Sequence[str]) -> list[tuple[str, int, int]]:
    """Shortest edit script between a and b as (tag, a_index, b_index) triples.

    Classic greedy forward search over diagonals ``k = x - y``; ``v[k]`` holds the
    furthest x reached on diagonal k. A snapshot of ``v`` is kept per edit count
    d so the path can be walked back. Memory is O((N+M) * D).
    """
    n, m = len(a), len(b)
    if n == 0:
        return [(INSERT, 0, j) for j in range(m)]
    if m == 0:
        return [(DELETE, i, 0) for i in range(n)]

    v: dict[int, int] = {1: 0}
    trace: list[dict[int, int]] = []
    final_d = -1
    for d in range(n + m + 1):
        trace.append(dict(v))
        for k in range(-d, d + 1, 2):
            if k == -d or (k != d and v[k - 1] < v[k + 1]):
                x = v[k + 1]  # step down: insertion
            else:
                x = v[k - 1] + 1  # step right: deletion
            y = x - k
            while x < n and y < m and a[x] == b[y]:
                x += 1
                y += 1
            v[k] = x
            if x >= n and y >= m:
                final_d = d
                break
        if final_d >= 0:
            break

    script: list[tuple[str, int, int]] = []
    x, y = n, m
    for d in range(final_d, -1, -1):
        v = trace[d]
        k = x - y
        if k == -d or (k != d and v[k - 1] < v[k + 1]):
            prev_k = k + 1
        else:
            prev_k = k - 1
        prev_x = v[prev_k]
        prev_y = prev_x - prev_k
        while x > prev_x and y > prev_y:
            x -= 1
            y -= 1
            script.append((EQUAL, x, y))
        if d > 0:
            if x == prev_x:
                script.append((INSERT, x, prev_y))
            else:
                script.append((DELETE, prev_x, y))
        x, y = prev_x, prev_y
    script.reverse()
    return script


def diff_lines(a: Sequence[str], b: Sequence[str]) -> list[Edit]:
    """Return a minimal edit script turning ``a`` into ``b``.

    Common prefix and suffix are stripped before the Myers search, which is
    where most of the time goes on typical source edits.
    """
    prefix = 0
    limit = min(len(a), len(b))
    while prefix < limit and a[prefix] == b[prefix]:
        prefix += 1
    suffix = 0
    while (
        suffix < limit - prefix
        and a[len(a) - 1 - suffix] == b[len(b) - 1 - suffix]
    ):
        suffix += 1

    edits = [Edit(EQUAL, i, i, a[i]) for i in range(prefix)]
    mid_a = a[prefix : len(a) - suffix]
    mid_b = b[prefix : len(b) - suffix]
    for tag, i, j in _myers_middle(mid_a, mid_b):
        line = mid_b[j] if tag == INSERT else mid_a[i]
        edits.append(Edit(tag, i + prefix, j + prefix, line))
    for s in range(suffix, 0, -1):
        i, j = len(a) - s, len(b) - s
        edits.append(Edit(EQUAL, i, j, a[i]))
    return edits


def group_hunks(edits: Sequence[Edit], context: int = 3) -> list[Hunk]:
    """Group an edit script into hunks with ``context`` unchanged lines each side.

    Two change blocks separated by at most ``2 * context`` equal lines share a
    hunk, as in GNU diff.
    """
    if context < 0:
        raise ValueError("context must be >= 0")
    changes = [i for i, e in enumerate(edits) if e.tag != EQUAL]
    if not changes:
        return []

    spans: list[list[int]] = []
    for idx in changes:
        if spans and idx - spans[-1][1] - 1 <= 2 * context:
            spans[-1][1] = idx
        else:
            spans.append([idx, idx])

    hunks: list[Hunk] = []
    for first, last in spans:
        lo = max(0, first - context)
        hi = min(len(edits) - 1, last + context)
        block = edits[lo : hi + 1]
        old_len = sum(1 for e in block if e.tag != INSERT)
        new_len = sum(1 for e in block if e.tag != DELETE)
        head = block[0]
        old_start = head.a_index + 1 if old_len else head.a_index
        new_start = head.b_index + 1 if new_len else head.b_index
        hunks.append(
            Hunk(old_start, old_len, new_start, new_len, [(e.tag, e.line) for e in block])
        )
    return hunks
