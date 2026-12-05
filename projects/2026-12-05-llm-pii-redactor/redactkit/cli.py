"""Command-line interface: scan, redact and restore JSONL message files.

Input records are JSON objects with at least an ``id`` and a ``text`` field.
One vault is shared across all records of a run, so a file is treated as one
conversation: the same email in two messages gets the same placeholder.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Iterator, Optional

from .detectors import DEFAULT_DETECTORS
from .redactor import Redactor, Vault

ALL_KINDS = [d.kind for d in DEFAULT_DETECTORS]


def read_jsonl(path: Path) -> Iterator[dict]:
    with path.open(encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            record = json.loads(line)
            if "text" not in record:
                raise ValueError(f"{path}:{lineno}: record has no 'text' field")
            record.setdefault("id", str(lineno))
            yield record


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for r in records:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")


def parse_kinds(raw: Optional[str]) -> Optional[list[str]]:
    if raw is None:
        return None
    kinds = [k.strip().upper() for k in raw.split(",") if k.strip()]
    unknown = sorted(set(kinds) - set(ALL_KINDS))
    if unknown:
        raise SystemExit(f"unknown kinds: {', '.join(unknown)} (choose from {', '.join(ALL_KINDS)})")
    return kinds


def cmd_scan(args: argparse.Namespace) -> int:
    redactor = Redactor(kinds=parse_kinds(args.kinds))
    totals: dict[str, int] = {}
    flagged = 0
    rows = []
    for record in read_jsonl(Path(args.input)):
        counts = redactor.redact(record["text"]).counts()
        if counts:
            flagged += 1
        for k, v in counts.items():
            totals[k] = totals.get(k, 0) + v
        rows.append((record["id"], counts))
    for rid, counts in rows:
        found = ", ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "-"
        print(f"{rid:<10} {found}")
    print(f"\n{flagged}/{len(rows)} records contain personal data")
    for k in sorted(totals):
        print(f"  {k:<12} {totals[k]}")
    return 1 if args.fail_on_find and flagged else 0


def cmd_redact(args: argparse.Namespace) -> int:
    redactor = Redactor(kinds=parse_kinds(args.kinds))
    out = []
    for record in read_jsonl(Path(args.input)):
        result = redactor.redact(record["text"])
        for w in result.warnings:
            print(f"warning [{record['id']}]: {w}", file=sys.stderr)
        out.append({**record, "text": result.text})
    write_jsonl(Path(args.output), out)
    vault_path = Path(args.vault)
    vault_path.parent.mkdir(parents=True, exist_ok=True)
    vault_path.write_text(redactor.vault.to_json() + "\n", encoding="utf-8")
    print(f"redacted {len(out)} records, {len(redactor.vault.by_token)} distinct values -> {args.output}")
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    vault = Vault.from_json(Path(args.vault).read_text(encoding="utf-8"))
    redactor = Redactor(vault=vault)
    out = []
    unknown: list[str] = []
    for record in read_jsonl(Path(args.input)):
        result = redactor.restore(record["text"])
        unknown.extend(t for t in result.unknown_tokens if t not in unknown)
        out.append({**record, "text": result.text})
    write_jsonl(Path(args.output), out)
    print(f"restored {len(out)} records -> {args.output}")
    if unknown:
        print(f"unknown placeholders left in place: {', '.join(unknown)}", file=sys.stderr)
        return 2
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="redactkit", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("scan", help="count personal data per record without changing it")
    s.add_argument("input")
    s.add_argument("--kinds", help="comma-separated subset of " + ",".join(ALL_KINDS))
    s.add_argument("--fail-on-find", action="store_true", help="exit 1 if anything is found")
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("redact", help="replace personal data with placeholders")
    r.add_argument("input")
    r.add_argument("--output", required=True)
    r.add_argument("--vault", required=True, help="where to write the placeholder map (keep private)")
    r.add_argument("--kinds", help="comma-separated subset of " + ",".join(ALL_KINDS))
    r.set_defaults(func=cmd_redact)

    t = sub.add_parser("restore", help="put original values back into model replies")
    t.add_argument("input")
    t.add_argument("--output", required=True)
    t.add_argument("--vault", required=True)
    t.set_defaults(func=cmd_restore)
    return p


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)
