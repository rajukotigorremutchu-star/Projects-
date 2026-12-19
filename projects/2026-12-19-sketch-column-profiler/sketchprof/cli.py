"""python -m sketchprof {profile,merge,compare}."""

from __future__ import annotations

import argparse
import json
import sys

from sketchprof.accuracy import compare, exact_columns
from sketchprof.profile import Params, TableProfile


def _quantiles(text: str) -> tuple[float, ...]:
    qs = tuple(float(x) for x in text.split(","))
    if not all(0 < q < 1 for q in qs):
        raise argparse.ArgumentTypeError("quantiles must be strictly between 0 and 1")
    return qs


def _add_output(p):
    p.add_argument("--top", type=int, default=5, help="heavy hitters to show per column")
    p.add_argument("--quantiles", type=_quantiles, default=(0.5, 0.9, 0.99))
    p.add_argument("--json", action="store_true", help="print the report as JSON")
    p.add_argument("--state-out", help="write the mergeable sketch state to this file")


def _add_params(p):
    p.add_argument("--delimiter", default=",")
    p.add_argument("--hll-p", type=int, default=12)
    p.add_argument("--cms-width", type=int, default=2048)
    p.add_argument("--cms-depth", type=int, default=4)
    p.add_argument("--kll-k", type=int, default=200)
    p.add_argument("--seed", type=int, default=0)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sketchprof", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("profile", help="profile CSV files (each one a partition)")
    p.add_argument("files", nargs="+")
    _add_params(p)
    _add_output(p)
    m = sub.add_parser("merge", help="merge saved sketch states without the data")
    m.add_argument("states", nargs="+")
    _add_output(m)
    c = sub.add_parser("compare", help="measure sketch error against exact statistics")
    c.add_argument("files", nargs="+")
    _add_params(c)
    c.add_argument("--top", type=int, default=5)
    c.add_argument("--quantiles", type=_quantiles, default=(0.5, 0.9, 0.99))
    c.add_argument("--json", action="store_true")
    c.add_argument("--max-distinct-error", type=float, help="fail if any column's relative error is above this")
    c.add_argument("--max-rank-error", type=float, help="fail if any quantile rank error is above this")
    return ap


def _params(args) -> Params:
    return Params(hll_p=args.hll_p, cms_width=args.cms_width, cms_depth=args.cms_depth,
                  kll_k=args.kll_k, seed=args.seed)


def profile_files(files, params: Params, delimiter: str = ",") -> TableProfile:
    """Profile each file on its own, then merge, as separate jobs would."""
    total = TableProfile(params)
    for path in files:
        part = TableProfile(params)
        part.add_csv(path, delimiter)
        total.merge(part)
    return total


def _fmt(x) -> str:
    if isinstance(x, float):
        return f"{x:.6g}"
    return str(x)


def render(report: dict) -> str:
    lines = [f"{report['rows']} rows from {len(report['sources'])} partition(s)"]
    for c in report["columns"]:
        lo, hi = c["distinct_range_2se"]
        lines.append(
            f"\n{c['column']} ({c['type']}): nulls {c['nulls']} ({c['null_rate']:.1%}), "
            f"~{c['distinct_estimate']} distinct [{lo}, {hi}]"
        )
        if c["near_unique"]:
            lines.append("  near-unique: top values omitted")
        elif c["top_values"]:
            tops = ", ".join(f"{t['value']}={t['count_upper']}" for t in c["top_values"])
            lines.append(f"  top: {tops}")
        if "numeric" in c:
            n = c["numeric"]
            qs = " ".join(f"{k}={_fmt(v)}" for k, v in n["quantiles"].items())
            lines.append(f"  min={_fmt(n['min'])} {qs} max={_fmt(n['max'])}")
    return "\n".join(lines)


def _emit(table: TableProfile, args) -> None:
    if args.state_out:
        with open(args.state_out, "w", encoding="utf-8") as fh:
            json.dump(table.to_dict(), fh)
    report = table.report(args.top, args.quantiles)
    print(json.dumps(report, indent=2) if args.json else render(report))


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.cmd == "profile":
            _emit(profile_files(args.files, _params(args), args.delimiter), args)
            return 0
        if args.cmd == "merge":
            tables = []
            for path in args.states:
                with open(path, encoding="utf-8") as fh:
                    tables.append(TableProfile.from_dict(json.load(fh)))
            total = tables[0]
            for t in tables[1:]:
                total.merge(t)
            _emit(total, args)
            return 0
        table = profile_files(args.files, _params(args), args.delimiter)
        rows = compare(table, exact_columns(args.files, args.delimiter), args.top, args.quantiles)
    except (OSError, ValueError, KeyError) as exc:
        print(f"sketchprof: error: {exc}", file=sys.stderr)
        return 2

    failures = []
    for r in rows:
        if args.max_distinct_error is not None and r["distinct_rel_error"] > args.max_distinct_error:
            failures.append(f"{r['column']}: distinct error {r['distinct_rel_error']:.2%}")
        rank = r["quantile_max_rank_error"]
        if args.max_rank_error is not None and rank is not None and rank > args.max_rank_error:
            failures.append(f"{r['column']}: quantile rank error {rank:.2%}")
    if args.json:
        print(json.dumps({"columns": rows, "failures": failures}, indent=2))
    else:
        print(f"{'column':<14}{'distinct':>10}{'estimate':>10}{'rel err':>9}{'top recall':>12}{'rank err':>10}")
        for r in rows:
            rank = "-" if r["quantile_max_rank_error"] is None else f"{r['quantile_max_rank_error']:.2%}"
            print(f"{r['column']:<14}{r['distinct_true']:>10}{r['distinct_estimate']:>10}"
                  f"{r['distinct_rel_error']:>9.2%}{r['top_recall']:>12.0%}{rank:>10}")
        for f in failures:
            print(f"FAIL {f}", file=sys.stderr)
    return 1 if failures else 0
