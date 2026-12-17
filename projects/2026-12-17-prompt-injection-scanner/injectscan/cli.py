"""Command-line entry point.

    python -m injectscan scan data/retrieved_docs.jsonl [--format json] [--fail-on suspicious]
    python -m injectscan quarantine data/retrieved_docs.jsonl --out wrapped.jsonl
    python -m injectscan rules

Input is JSON Lines with ``id`` and ``text`` fields, or any other file (or ``-`` for
stdin), which is read as a single document. Exit codes: 0 nothing at or above the
``--fail-on`` verdict, 1 at least one document at or above it, 2 bad input or usage.
"""

from __future__ import annotations

import argparse
import json
import sys

from injectscan.quarantine import wrap
from injectscan.rules import RULES, STRUCTURAL, rule_ids
from injectscan.scanner import VERDICTS, Policy, scan


class InputError(Exception):
    pass


def load_documents(path: str) -> list[tuple[str, str]]:
    try:
        raw = sys.stdin.read() if path == "-" else open(path, encoding="utf-8").read()
    except OSError as exc:
        raise InputError(f"cannot read {path}: {exc.strerror}") from exc
    if not path.endswith(".jsonl"):
        return [(path, raw)]
    docs = []
    for lineno, line in enumerate(raw.splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise InputError(f"{path}:{lineno}: invalid JSON ({exc.msg})") from exc
        if not isinstance(obj, dict) or not isinstance(obj.get("text"), str):
            raise InputError(f"{path}:{lineno}: expected an object with a string 'text'")
        docs.append((str(obj.get("id", f"line-{lineno}")), obj["text"]))
    return docs


def _policy(args: argparse.Namespace) -> Policy:
    unknown = set(args.disable) - set(rule_ids())
    if unknown:
        raise InputError("unknown rule id(s): " + ", ".join(sorted(unknown)))
    try:
        return Policy(args.suspicious, args.block, frozenset(args.disable))
    except ValueError as exc:
        raise InputError(str(exc)) from exc


def _print_text(results) -> None:
    counts = {v: 0 for v in VERDICTS}
    for doc_id, res in results:
        counts[res.verdict] += 1
        print(f"[{res.verdict:<10}] {res.score:.2f}  {doc_id}")
        for f in res.findings:
            via = "" if f.via == "text" else f" (via {f.via})"
            print(f"      {f.rule_id} w={f.weight}{via} @{f.start}-{f.end}: {f.excerpt}")
    print(f"{len(results)} documents: " + ", ".join(f"{counts[v]} {v}" for v in VERDICTS))


def cmd_scan(args) -> int:
    policy = _policy(args)
    results = [(doc_id, scan(text, policy)) for doc_id, text in load_documents(args.path)]
    if args.format == "json":
        print(json.dumps([{"id": d, **r.to_dict()} for d, r in results], indent=2))
    else:
        _print_text(results)
    threshold = VERDICTS.index(args.fail_on)
    return 1 if any(VERDICTS.index(r.verdict) >= threshold for _, r in results) else 0


def cmd_quarantine(args) -> int:
    policy = _policy(args)
    out = open(args.out, "w", encoding="utf-8") if args.out else sys.stdout
    try:
        for doc_id, text in load_documents(args.path):
            res = scan(text, policy)
            row = {"id": doc_id, "verdict": res.verdict, "text": wrap(text, doc_id, res)}
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    finally:
        if out is not sys.stdout:
            out.close()
    return 0


def cmd_rules(args) -> int:
    for r in RULES:
        print(f"{r.id:<32} {r.weight:.2f}  {r.description}")
    for rule_id, (weight, desc) in STRUCTURAL.items():
        print(f"{rule_id:<32} {weight:.2f}  {desc}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="injectscan", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name, fn in (("scan", cmd_scan), ("quarantine", cmd_quarantine)):
        sp = sub.add_parser(name)
        sp.add_argument("path", help=".jsonl with id/text, any text file, or - for stdin")
        sp.add_argument("--suspicious", type=float, default=0.3)
        sp.add_argument("--block", type=float, default=0.7)
        sp.add_argument("--disable", action="append", default=[], metavar="RULE_ID")
        sp.set_defaults(func=fn)
    scan_p = sub.choices["scan"]
    scan_p.add_argument("--format", choices=("text", "json"), default="text")
    scan_p.add_argument("--fail-on", choices=("suspicious", "block"), default="block")
    sub.choices["quarantine"].add_argument("--out", help="write JSON Lines here (default stdout)")
    sub.add_parser("rules").set_defaults(func=cmd_rules)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        return args.func(args)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
