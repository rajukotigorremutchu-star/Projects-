"""linepatch command line: diff two files, apply a patch, or summarise one."""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from linepatch.diff import split_lines
from linepatch.patch import FAILED, apply_hunks, format_reject
from linepatch.unified import DEV_NULL, FilePatch, PatchParseError, parse_patch, unified_diff


def _read(path: Path) -> list[str]:
    # newline="" keeps \r\n intact so CRLF files round-trip unchanged.
    with open(path, encoding="utf-8", newline="") as fh:
        return split_lines(fh.read())


def _write(path: Path, lines: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write("".join(lines))


def strip_path(path: str, strip: int) -> PurePosixPath:
    """Drop ``strip`` leading components (like ``patch -p``) and refuse escapes."""
    parts = PurePosixPath(path).parts
    if PurePosixPath(path).is_absolute() or ".." in parts:
        raise ValueError(f"refusing unsafe path {path!r}")
    if len(parts) <= strip:
        raise ValueError(f"cannot strip {strip} components from {path!r}")
    return PurePosixPath(*parts[strip:])


@dataclass
class PlannedFile:
    patch: FilePatch
    target: Path
    new_lines: list[str]
    delete: bool


def cmd_diff(args: argparse.Namespace) -> int:
    old = _read(Path(args.old))
    new = _read(Path(args.new))
    text = unified_diff(old, new, args.old, args.new, context=args.unified)
    sys.stdout.write(text)
    return 1 if text else 0  # same convention as diff(1)


def cmd_apply(args: argparse.Namespace) -> int:
    try:
        patches = parse_patch(Path(args.patch).read_text(encoding="utf-8"))
    except PatchParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    root = Path(args.directory)
    planned: list[PlannedFile] = []
    any_failed = False

    for fp in patches:
        creating = fp.is_deletion if args.reverse else fp.is_creation
        deleting = fp.is_creation if args.reverse else fp.is_deletion
        name = fp.old_path if fp.is_deletion else fp.new_path
        try:
            target = root / strip_path(name, args.strip)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if creating:
            if target.exists():
                print(f"{target}: already exists, refusing to create", file=sys.stderr)
                any_failed = True
                continue
            current: list[str] = []
        elif not target.exists():
            print(f"{target}: missing", file=sys.stderr)
            any_failed = True
            continue
        else:
            current = _read(target)

        result = apply_hunks(
            current, fp.hunks, reverse=args.reverse, max_offset=args.max_offset
        )
        print(f"{target}:")
        for h in result.hunks:
            detail = f" (offset {h.offset:+d})" if h.offset else ""
            extra = f": {h.reason}" if h.reason else ""
            print(f"  hunk #{h.index} {h.status} at line {h.line}{detail}{extra}")
        if not result.ok:
            any_failed = True
            if args.partial and not args.dry_run:
                hunks = [h.reversed() for h in fp.hunks] if args.reverse else fp.hunks
                _write(target.with_name(target.name + ".rej"), [format_reject(hunks, result.hunks)])
        if deleting and result.ok and result.lines:
            print(f"  {target}: not empty after removal, keeping file", file=sys.stderr)
            any_failed = True
            deleting = False
        planned.append(PlannedFile(fp, target, result.lines, deleting and result.ok))

    if args.dry_run:
        print("dry run: no files written")
    elif any_failed and not args.partial:
        print("some hunks failed: no files written (use --partial to keep the rest)")
    else:
        for item in planned:
            if item.delete:
                item.target.unlink()
            else:
                _write(item.target, item.new_lines)
    return 1 if any_failed else 0


def cmd_stat(args: argparse.Namespace) -> int:
    try:
        patches = parse_patch(Path(args.patch).read_text(encoding="utf-8"))
    except PatchParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    total_add = total_del = 0
    rows = []
    for fp in patches:
        added, removed = fp.stats()
        total_add += added
        total_del += removed
        name = fp.old_path if fp.new_path == DEV_NULL else fp.new_path
        rows.append((name, added, removed))
    width = max((len(r[0]) for r in rows), default=0)
    for name, added, removed in rows:
        print(f" {name:<{width}} | {added + removed:>4} {'+' * added}{'-' * removed}")
    print(
        f" {len(rows)} file{'s' if len(rows) != 1 else ''} changed, "
        f"{total_add} insertions(+), {total_del} deletions(-)"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="linepatch", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("diff", help="unified diff of two files (exit 1 if they differ)")
    p.add_argument("old")
    p.add_argument("new")
    p.add_argument("-U", "--unified", type=int, default=3, help="context lines (default 3)")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("apply", help="apply a unified diff to files under a directory")
    p.add_argument("patch")
    p.add_argument("-d", "--directory", default=".", help="directory to apply in")
    p.add_argument("-p", "--strip", type=int, default=1, help="leading path parts to drop (default 1)")
    p.add_argument("-R", "--reverse", action="store_true", help="undo the patch")
    p.add_argument("--max-offset", type=int, default=100, help="how far to search for moved context")
    p.add_argument("--dry-run", action="store_true", help="report only, write nothing")
    p.add_argument("--partial", action="store_true", help="write successful hunks and .rej files")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("stat", help="diffstat-style summary of a patch")
    p.add_argument("patch")
    p.set_defaults(func=cmd_stat)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
