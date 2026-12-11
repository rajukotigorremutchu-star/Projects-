"""Command line: ``python -m schemaevo infer|check``.

Exit codes: 0 success / compatible, 1 incompatible under the chosen mode,
2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import sys

from schemaevo.compat import MODES, breaking, compare, summarize
from schemaevo.jsonl import Reject, infer_files, load_schema_or_infer, save_schema


def _print_rejects(rejects: list[Reject], out) -> None:
    for r in rejects:
        print(f"reject {r.source}:{r.line}: {r.error}", file=out)


def format_schema(schema: dict) -> str:
    lines = [f"{schema['records']} records, {len(schema['fields'])} fields"]
    width = max((len(p) for p in schema["fields"]), default=4)
    for path, spec in schema["fields"].items():
        flags = []
        if not spec["required"]:
            flags.append("optional")
        if spec["nullable"]:
            flags.append("nullable")
        types = "|".join(spec["types"]) or "(null only)"
        lines.append(f"  {path:<{width}}  {types:<16} {' '.join(flags)}".rstrip())
    return "\n".join(lines)


def format_changes(changes, violations) -> str:
    if not changes:
        return "no schema changes"
    bad = set(violations)
    lines = []
    for c in changes:
        marker = "BREAKING" if c in bad else "ok"
        flags = f"backward={'yes' if c.backward_ok else 'no'} forward={'yes' if c.forward_ok else 'no'}"
        lines.append(f"{marker:<8} {c.path}: {c.kind} ({c.detail}) [{flags}]")
    return "\n".join(lines)


def cmd_infer(args) -> int:
    schema, rejects = infer_files(args.files)
    _print_rejects(rejects, sys.stderr)
    if args.output:
        save_schema(schema, args.output)
        print(f"wrote {args.output}: {schema['records']} records, {len(schema['fields'])} fields, {len(rejects)} rejects")
    else:
        print(format_schema(schema))
    return 0


def cmd_check(args) -> int:
    old, old_rejects = load_schema_or_infer(args.old)
    new, new_rejects = load_schema_or_infer(args.new)
    _print_rejects(old_rejects + new_rejects, sys.stderr)
    changes = compare(old, new)
    violations = breaking(changes, args.mode)
    if args.json:
        report = {
            "mode": args.mode,
            "compatible": not violations,
            "summary": summarize(changes),
            "changes": [c.to_dict() for c in changes],
            "breaking": [c.to_dict() for c in violations],
        }
        print(json.dumps(report, indent=2))
    else:
        print(format_changes(changes, violations))
        verdict = "compatible" if not violations else f"INCOMPATIBLE ({len(violations)} breaking)"
        print(f"mode={args.mode}: {verdict}")
    return 1 if violations else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="schemaevo", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    infer = sub.add_parser("infer", help="infer a schema from JSONL files")
    infer.add_argument("files", nargs="+")
    infer.add_argument("-o", "--output", help="write schema JSON here instead of printing a table")
    infer.set_defaults(func=cmd_infer)

    check = sub.add_parser("check", help="compare two schemas (.json) or datasets (.jsonl)")
    check.add_argument("--old", required=True)
    check.add_argument("--new", required=True)
    check.add_argument("--mode", choices=MODES, default="backward")
    check.add_argument("--json", action="store_true", help="print a JSON report")
    check.set_defaults(func=cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
