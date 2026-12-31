"""Command line interface: python -m compactplan plan|check.

Exit codes: 0 ok, 1 a gate failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import timedelta

from compactplan.manifest import ManifestError, load_manifest, parse_time
from compactplan.planner import MIB, PlanConfig, build_plan
from compactplan.report import render_text, to_document
from compactplan.staleness import check_plan, render_checks


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="compactplan")
    sub = parser.add_subparsers(dest="command", required=True)

    plan = sub.add_parser("plan", help="plan compaction jobs from a manifest")
    plan.add_argument("manifest")
    plan.add_argument("--as-of", required=True, help="ISO-8601 time the plan is made for")
    plan.add_argument("--target-mib", type=float, default=128.0)
    plan.add_argument("--small-fraction", type=float, default=0.75)
    plan.add_argument("--min-input-files", type=int, default=2)
    plan.add_argument("--cooldown-minutes", type=float, default=60.0)
    plan.add_argument("--max-rewrite-mib", type=float, default=None)
    plan.add_argument("--max-small-ratio-after", type=float, default=None,
                      help="exit 1 if the projected small-file ratio after the plan is higher")
    plan.add_argument("--json", action="store_true", help="print the JSON plan")
    plan.add_argument("--out", help="also write the JSON plan to this file")

    check = sub.add_parser("check", help="re-check a saved plan against a newer manifest")
    check.add_argument("plan", help="JSON plan written by `plan --out`")
    check.add_argument("manifest")
    check.add_argument("--json", action="store_true")
    return parser


def _cmd_plan(args) -> int:
    entries = load_manifest(args.manifest)
    try:
        as_of = parse_time(args.as_of)
        config = PlanConfig(
            target_bytes=int(args.target_mib * MIB),
            small_fraction=args.small_fraction,
            min_input_files=args.min_input_files,
            cooldown=timedelta(minutes=args.cooldown_minutes),
            max_rewrite_bytes=None if args.max_rewrite_mib is None else int(args.max_rewrite_mib * MIB),
        )
    except ValueError as exc:
        raise ManifestError(f"bad option: {exc}") from None
    plan = build_plan(entries, config, as_of)
    doc = to_document(plan)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=2)
            handle.write("\n")
    print(json.dumps(doc, indent=2) if args.json else render_text(plan))
    gate = args.max_small_ratio_after
    if gate is not None and doc["summary"]["small_ratio_after"] > gate:
        print(f"FAIL: small-file ratio after plan {doc['summary']['small_ratio_after']:.1%} "
              f"> {gate:.1%}", file=sys.stderr)
        return 1
    return 0


def _cmd_check(args) -> int:
    try:
        with open(args.plan, encoding="utf-8") as handle:
            doc = json.load(handle)
    except OSError as exc:
        raise ManifestError(f"{args.plan}: cannot open ({exc.strerror})") from None
    except json.JSONDecodeError as exc:
        raise ManifestError(f"{args.plan}: not JSON ({exc.msg} at line {exc.lineno})") from None
    checks = check_plan(doc, load_manifest(args.manifest))
    if args.json:
        print(json.dumps([
            {"id": c.job_id, "stale": c.stale, "missing": c.missing,
             "changed": c.changed, "new_in_partition": c.new_in_partition}
            for c in checks
        ], indent=2))
    else:
        print(render_checks(checks))
    return 1 if any(c.stale for c in checks) else 0


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        return _cmd_check(args) if args.command == "check" else _cmd_plan(args)
    except ManifestError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
