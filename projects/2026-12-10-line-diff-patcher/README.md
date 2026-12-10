# linepatch — Myers line diff, unified diff writer/parser and patch applier

## Problem

Code review tools, config management and "suggested fix" bots all need to
produce a patch from two versions of a file and later apply it to a file that
may have moved on since. Getting that right has a few sharp edges: the diff
should be minimal, a file without a final newline must survive a round trip,
the target may have extra lines above the change, the patch may already be
applied, and when part of it truly conflicts nothing should be half-written.

`linepatch` is a small, dependency-free implementation of that pipeline: a
Myers diff, a unified-diff writer and parser, an applier with offset search
and conflict reports, and a CLI.

## Architecture

```
linepatch/
  diff.py     Myers O(ND) shortest edit script, common prefix/suffix trimming,
              grouping into hunks with N context lines (GNU-style header numbers)
  unified.py  format_hunk / unified_diff writer; parse_patch reader with count
              checks, "\ No newline at end of file", git preambles, /dev/null
  patch.py    apply_hunks: exact-context search outward from the expected line,
              drift carried between hunks, already-applied detection, reverse
              mode, per-hunk results; format_reject for .rej output
  cli.py      `diff`, `apply`, `stat` subcommands
data/
  old/ new/       two versions of a tiny service (Python file, YAML, new NOTES.md)
  release.patch   `old` -> `new` as a 3-file patch (one file created)
  drifted/        `old` with a 3-line license header added at the top
  conflict/       `old` with log_level changed, so one hunk cannot apply
```

How a hunk is placed:

1. Expected line = header line + net lines added by earlier hunks + the offset
   the previous hunk was found at.
2. Look for the hunk's old block (context and removed lines) at that line, then
   at distance 1, 2, ... up to `--max-offset` above and below, never inside a
   region an earlier hunk already rewrote.
3. If not found but the hunk's new block is there, mark it `already-applied`.
4. Otherwise mark it `failed`, keep going, and let the caller decide.

## Setup

```bash
cd projects/2026-12-10-line-diff-patcher
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 37 passed
```

## Usage

```bash
# Unified diff (exit 1 when the files differ, like diff(1))
python -m linepatch diff data/old/settings.yaml data/new/settings.yaml

# Summary of a patch
python -m linepatch stat data/release.patch
#  3 files changed, 12 insertions(+), 4 deletions(-)

# Apply to a copy of a tree whose file gained 3 header lines
cp -r data/drifted /tmp/tree
python -m linepatch apply data/release.patch -d /tmp/tree
#   hunk #1 applied-with-offset at line 4 (offset +3)

# Undo it
python -m linepatch apply data/release.patch -d /tmp/tree -R

# A real conflict: nothing is written unless --partial (which also writes .rej files)
cp -r data/conflict /tmp/conflict
python -m linepatch apply data/release.patch -d /tmp/conflict            # exit 1, no writes
python -m linepatch apply data/release.patch -d /tmp/conflict --partial  # settings.yaml.rej
```

`apply` options: `-p N` strips leading path parts (default 1, for `a/` `b/`),
`--dry-run` reports without writing, `--max-offset` bounds the search.

Library use:

```python
from linepatch.diff import split_lines
from linepatch.unified import unified_diff, parse_patch
from linepatch.patch import apply_hunks

text = unified_diff(split_lines(old), split_lines(new), "a/f", "b/f")
(fp,) = parse_patch(text)
result = apply_hunks(split_lines(current), fp.hunks)
print(result.ok, [h.status for h in result.hunks])
```

## Design decisions

- **Lines keep their terminators.** Comparing `"x\n"` and `"x"` as different
  lines makes a missing final newline a normal change, written with the
  standard `\ No newline at end of file` marker; files are read with
  `newline=""` so CRLF content is preserved byte for byte.
- **Myers, with prefix/suffix trimming first.** The diff is minimal (a test
  checks the change count against an LCS on random inputs). Trimming the
  common head and tail keeps the O(ND) search on the part that changed.
- **No fuzz.** GNU patch can drop context lines to force a match; that is a
  common source of silently wrong patches, so here context must match exactly
  and only the position may move.
- **Drift is carried forward.** Once a hunk is found 3 lines lower, later hunks
  are looked for 3 lines lower too, so a shifted file costs one search, not one
  per hunk. Reported offsets are relative to the header.
- **All-or-nothing by default.** `apply` computes every file in memory first and
  writes only if every hunk succeeded. `--partial` opts into GNU-like behaviour
  with `.rej` files.
- **Already-applied is a success.** Re-running a patch reports
  `already-applied` instead of failing, which makes it safe in scripts.
- **Paths are checked.** Absolute paths and `..` components in patch headers
  are refused so a patch cannot write outside `-d`.

## Limitations

- Memory for the Myers trace is O((N+M)·D); fine for source files, not for
  very large files with many differences. There is no linear-space variant and
  no patience/histogram diff, so moved blocks can produce noisier hunks than
  `git diff` would.
- Only unified format is supported: no context or normal diffs, no git binary
  patches, renames, copies or mode changes (those `diff --git` extended header
  lines are skipped).
- Text is read as UTF-8; other encodings and binary files are not handled.
- Pure insertions with zero context lines are placed by line number alone, so
  if the target has drifted they land in the wrong place. Use `-U 1` or more
  when producing patches for files that may change.
- `stat` prints paths as written in the patch (with the `b/` prefix).
- Performance has not been benchmarked; only the small inputs in `data/` and
  the randomized tests have been run.
