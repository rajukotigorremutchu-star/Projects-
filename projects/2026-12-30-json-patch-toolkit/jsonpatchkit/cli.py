"""Command-line interface.

Exit codes:
  0  success (diff: documents are equal, or --exit-code not given)
  1  diff --exit-code found differences, or a ``test`` op failed (conflict)
  2  bad input: unreadable JSON, malformed patch, or a path that does not resolve
"""

import argparse
import json
import sys

from jsonpatchkit import pointer
from jsonpatchkit.diff import diff, summarize
from jsonpatchkit.errors import PatchError, PointerError, TestFailed
from jsonpatchkit.patch import apply_patch


class InputError(Exception):
    pass


def load_json(path):
    try:
        if path == "-":
            return json.load(sys.stdin)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as exc:
        raise InputError(f"{path}: {exc.strerror}") from None
    except json.JSONDecodeError as exc:
        raise InputError(f"{path}: invalid JSON at line {exc.lineno} column {exc.colno}: {exc.msg}") from None


def dump(value, out, indent):
    text = json.dumps(value, indent=indent, ensure_ascii=False, sort_keys=False)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    else:
        print(text)


def format_summary(patch):
    counts = summarize(patch)
    parts = ", ".join(f"{n} {name}" for name, n in counts.items())
    return f"{len(patch)} ops" + (f" ({parts})" if parts else "")


def cmd_diff(args):
    patch = diff(load_json(args.source), load_json(args.target), guard=args.guard)
    dump(patch, args.output, args.indent)
    if args.stats:
        print(format_summary(patch), file=sys.stderr)
    return 1 if args.exit_code and patch else 0


def cmd_apply(args):
    result = apply_patch(load_json(args.document), load_json(args.patch))
    dump(result, args.output, args.indent)
    return 0


def cmd_check(args):
    patch = load_json(args.patch)
    apply_patch(load_json(args.document), patch)
    print(f"ok: {format_summary(patch)} apply cleanly")
    return 0


def cmd_get(args):
    dump(pointer.resolve(load_json(args.document), args.pointer), None, args.indent)
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="jsonpatchkit", description="RFC 6902 JSON Patch diff and apply")
    parser.add_argument("--indent", type=int, default=2, help="output indent (default 2)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("diff", help="print a patch that turns SOURCE into TARGET")
    p.add_argument("source")
    p.add_argument("target")
    p.add_argument("--guard", action="store_true", help="add a test op before every remove/replace")
    p.add_argument("--exit-code", action="store_true", help="exit 1 when the documents differ")
    p.add_argument("--stats", action="store_true", help="print an op count summary to stderr")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("apply", help="apply PATCH to DOCUMENT and print the result")
    p.add_argument("document")
    p.add_argument("patch")
    p.add_argument("-o", "--output")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("check", help="report whether PATCH applies to DOCUMENT, write nothing")
    p.add_argument("document")
    p.add_argument("patch")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("get", help="print the value at a JSON Pointer")
    p.add_argument("document")
    p.add_argument("pointer")
    p.set_defaults(func=cmd_get)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except TestFailed as exc:
        print(f"conflict: {exc}", file=sys.stderr)
        return 1
    except (PatchError, PointerError, InputError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
