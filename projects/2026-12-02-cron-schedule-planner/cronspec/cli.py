"""Command-line interface.

    python -m cronspec next "*/15 9-17 * * MON-FRI" --after 2026-12-02T08:00 -n 5
    python -m cronspec lint data/crontab.txt --now 2026-12-02T00:00 --hours 24
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime

from cronspec.lint import lint
from cronspec.parser import CronParseError
from cronspec.schedule import NeverRuns, next_runs


def _parse_time(text: str | None) -> datetime:
    return datetime.fromisoformat(text) if text else datetime.now()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cronspec", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)

    nxt = sub.add_parser("next", help="show upcoming run times of one expression")
    nxt.add_argument("expression")
    nxt.add_argument("--after", help="ISO datetime to start from (default: now)")
    nxt.add_argument("-n", "--count", type=int, default=5)

    lnt = sub.add_parser("lint", help="check a crontab file")
    lnt.add_argument("path")
    lnt.add_argument("--now", help="ISO datetime the check starts at (default: now)")
    lnt.add_argument("--hours", type=int, default=24, help="collision window size")
    lnt.add_argument("--max-concurrent", type=int, default=3,
                     help="warn when more jobs than this start in the same minute")
    lnt.add_argument("--json", action="store_true", help="print a JSON report")
    return parser


def _cmd_next(args) -> int:
    try:
        runs = next_runs(args.expression, _parse_time(args.after), args.count)
    except (CronParseError, NeverRuns) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    for run in runs:
        print(f"{run:%Y-%m-%d %H:%M} {run:%a}")
    return 0


def _cmd_lint(args) -> int:
    with open(args.path, encoding="utf-8") as handle:
        text = handle.read()
    report = lint(text, _parse_time(args.now), args.hours, args.max_concurrent)
    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(f"{len(report.jobs)} job(s), {len(report.findings)} finding(s)")
        for f in report.findings:
            where = f"line {f.line_no}" if f.line_no else "crontab"
            print(f"  {f.severity.upper():7} {where:8} {f.code}: {f.message}")
        for minute, n in report.peak_minutes:
            print(f"  peak {minute:%Y-%m-%d %H:%M}: {n} jobs start")
    return 1 if report.has_errors else 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "next":
        return _cmd_next(args)
    return _cmd_lint(args)
