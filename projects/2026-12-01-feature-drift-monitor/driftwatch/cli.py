"""Command-line entry point.

Exit codes: 0 no drift, 1 drift or missing column (or warnings with
--fail-on-warn), 2 unreadable input or bad arguments.
"""
from __future__ import annotations

import argparse
import json
import sys

from .monitor import Thresholds, build_report, read_columns


def format_table(report: dict) -> str:
    lines = [f"rows: baseline={report['rows']['baseline']} current={report['rows']['current']}",
             f"{'column':<22}{'kind':<13}{'status':<16}{'psi':>8}  reasons"]
    for col in report["columns"]:
        psi = col["metrics"].get("psi")
        psi_s = f"{psi:.3f}" if psi is not None else "-"
        reasons = "; ".join(col["reasons"]) or "-"
        lines.append(f"{col['column']:<22}{col['kind']:<13}{col['status']:<16}{psi_s:>8}  {reasons}")
    if report["unexpected_columns"]:
        lines.append(f"unexpected columns in current data: {', '.join(report['unexpected_columns'])}")
    s = report["summary"]
    lines.append(f"summary: {s['drift']} drift, {s['missing_column']} missing, {s['warn']} warn, {s['ok']} ok")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="driftwatch", description="Compare a current CSV against a baseline for feature drift.")
    ap.add_argument("baseline")
    ap.add_argument("current")
    ap.add_argument("--out", help="write the JSON report to this path")
    ap.add_argument("--ignore", action="append", default=[], help="column to skip (repeatable), e.g. an id")
    ap.add_argument("--bins", type=int, default=10)
    ap.add_argument("--psi-warn", type=float, default=0.10)
    ap.add_argument("--psi-drift", type=float, default=0.25)
    ap.add_argument("--ks-alpha", type=float, default=0.01)
    ap.add_argument("--fail-on-warn", action="store_true")
    args = ap.parse_args(argv)

    if not args.psi_warn < args.psi_drift:
        print("error: --psi-warn must be below --psi-drift", file=sys.stderr)
        return 2
    try:
        baseline = read_columns(args.baseline)
        current = read_columns(args.current)
        th = Thresholds(psi_warn=args.psi_warn, psi_drift=args.psi_drift,
                        ks_alpha=args.ks_alpha, bins=args.bins)
        report = build_report(baseline, current, th, ignore=args.ignore)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(format_table(report))
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
            fh.write("\n")
    s = report["summary"]
    if s["drift"] or s["missing_column"]:
        return 1
    if args.fail_on_warn and s["warn"]:
        return 1
    return 0
