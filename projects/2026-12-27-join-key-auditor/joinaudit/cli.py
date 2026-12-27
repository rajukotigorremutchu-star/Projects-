"""python -m joinaudit check LEFT.csv RIGHT.csv --on col[,col] [expectations]

Exit codes: 0 all expectations met, 1 an expectation failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from joinaudit.analyze import analyze
from joinaudit.expect import CARDINALITIES, Expectations, check
from joinaudit.keys import MissingKeyColumn, read_csv_keys
from joinaudit.nearmiss import find_near_misses
from joinaudit.report import render_text, to_dict


def _cols(text: str) -> list:
    cols = [c.strip() for c in text.split(",") if c.strip()]
    if not cols:
        raise argparse.ArgumentTypeError("need at least one column")
    return cols


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="joinaudit", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="audit the join keys of two CSV files")
    c.add_argument("left")
    c.add_argument("right")
    c.add_argument("--on", type=_cols, help="key columns present on both sides")
    c.add_argument("--left-on", type=_cols)
    c.add_argument("--right-on", type=_cols)
    c.add_argument("--expect", choices=CARDINALITIES, help="most permissive cardinality allowed")
    c.add_argument("--max-fanout", type=float)
    c.add_argument("--min-left-match", type=float)
    c.add_argument("--min-right-match", type=float)
    c.add_argument("--max-null-keys", type=float, help="max share of null-key rows per side")
    c.add_argument("--max-top-key-share", type=float)
    c.add_argument("--top", type=int, default=5, help="hot keys to list")
    c.add_argument("--json", action="store_true", help="print the JSON report")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    left_on = args.left_on or args.on
    right_on = args.right_on or args.on
    if not left_on or not right_on:
        print("joinaudit: give --on, or both --left-on and --right-on", file=sys.stderr)
        return 2
    try:
        left = read_csv_keys(args.left, left_on, name=Path(args.left).stem)
        right = read_csv_keys(args.right, right_on, name=Path(args.right).stem)
        analysis = analyze(left, right, top=args.top)
    except (OSError, MissingKeyColumn, ValueError) as exc:
        print(f"joinaudit: {exc}", file=sys.stderr)
        return 2
    exp = Expectations(
        cardinality=args.expect,
        max_fanout=args.max_fanout,
        min_left_match=args.min_left_match,
        min_right_match=args.min_right_match,
        max_null_key_rate=args.max_null_keys,
        max_top_key_share=args.max_top_key_share,
    )
    violations = check(analysis, exp)
    near = find_near_misses(analysis)
    if args.json:
        print(json.dumps(to_dict(analysis, near, violations), indent=2))
    else:
        print(render_text(analysis, near, violations))
    return 1 if violations else 0
