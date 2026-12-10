"""Apply unified-diff hunks to a list of lines.

Each hunk's old block (context + removed lines) is looked for at the position
its header names, adjusted by the line-count changes and drift of the hunks
already applied. If it is not there, positions are tried at increasing
distance up to ``max_offset`` in both directions. There is no fuzz: context
must match exactly. A hunk whose *new* block is already present is reported
as already applied instead of failing, which makes re-running a patch safe.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from linepatch.diff import Hunk

APPLIED = "applied"
OFFSET = "applied-with-offset"
ALREADY = "already-applied"
FAILED = "failed"


@dataclass(frozen=True)
class HunkResult:
    index: int  # 1-based hunk number within the file
    status: str
    offset: int = 0  # lines away from where the header says (after earlier hunks)
    line: int = 0  # 1-based line in the working file where it matched
    reason: str = ""


@dataclass
class ApplyResult:
    lines: list[str]
    hunks: list[HunkResult] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(h.status != FAILED for h in self.hunks)

    @property
    def failed(self) -> list[HunkResult]:
        return [h for h in self.hunks if h.status == FAILED]


def _matches(lines: Sequence[str], block: Sequence[str], pos: int) -> bool:
    if pos < 0 or pos + len(block) > len(lines):
        return False
    return all(lines[pos + k] == block[k] for k in range(len(block)))


def _search(
    lines: Sequence[str], block: Sequence[str], expected: int, floor: int, max_offset: int
) -> int | None:
    """Nearest position >= floor where block matches, preferring earlier on ties."""
    for distance in range(max_offset + 1):
        for pos in (expected - distance, expected + distance) if distance else (expected,):
            if pos >= floor and _matches(lines, block, pos):
                return pos
    return None


def apply_hunks(
    lines: Sequence[str],
    hunks: Sequence[Hunk],
    *,
    reverse: bool = False,
    max_offset: int = 100,
) -> ApplyResult:
    """Apply hunks in order and report each one.

    Failed hunks are skipped and the rest are still attempted, so the result
    holds a partial application when ``ok`` is False; callers that need
    all-or-nothing behaviour should discard ``lines`` in that case.
    """
    work = list(lines)
    result = ApplyResult(work)
    delta = 0  # net lines added by hunks applied so far
    drift = 0  # offset found for the previous hunk, carried forward
    floor = 0  # hunks must not overlap the region already rewritten

    for number, original in enumerate(hunks, start=1):
        hunk = original.reversed() if reverse else original
        old_block = hunk.old_lines()
        new_block = hunk.new_lines()
        header_pos = hunk.old_start - 1 if hunk.old_len else hunk.old_start
        expected = header_pos + delta + drift

        if not old_block:
            # Pure insertion with no context: only the header says where.
            pos = min(max(expected, floor), len(work))
        else:
            pos = _search(work, old_block, expected, floor, max_offset)

        if pos is None:
            already = (
                _search(work, new_block, expected, floor, max_offset) if new_block else None
            )
            if already is not None:
                drift = already - (header_pos + delta)
                result.hunks.append(HunkResult(number, ALREADY, drift, already + 1))
                floor = already + len(new_block)
                continue
            result.hunks.append(
                HunkResult(
                    number,
                    FAILED,
                    line=expected + 1,
                    reason=f"context not found within {max_offset} lines of line {expected + 1}",
                )
            )
            continue

        work[pos : pos + len(old_block)] = new_block
        drift = pos - (header_pos + delta)
        result.hunks.append(HunkResult(number, OFFSET if drift else APPLIED, drift, pos + 1))
        delta += len(new_block) - len(old_block)
        floor = pos + len(new_block)

    result.lines = work
    return result


def format_reject(hunks: Sequence[Hunk], results: Sequence[HunkResult]) -> str:
    """Rejected hunks in unified format, like the ``.rej`` file GNU patch writes."""
    from linepatch.unified import format_hunk

    failed = {r.index for r in results if r.status == FAILED}
    return "".join(format_hunk(h) for n, h in enumerate(hunks, 1) if n in failed)
