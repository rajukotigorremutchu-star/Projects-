"""Command-line entry point.

    python -m rankeval eval    --qrels Q --run R [--k 5 10] [--per-query] [--json]
    python -m rankeval compare --qrels Q --run-a A --run-b B [--metric ndcg@10] [--seed 0] [--json]

Exit codes: 0 success, 2 bad input (unreadable or malformed file, unknown metric).
"""

from __future__ import annotations

import argparse
import json
import sys

from rankeval.compare import compare_runs
from rankeval.io import FormatError, parse_qrels, parse_run
from rankeval.metrics import evaluate_run, metric_names


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rankeval", description="Offline ranking evaluation.")
    sub = parser.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--qrels", required=True, help="judgments: query doc relevance")
    common.add_argument("--k", type=int, nargs="+", default=[5, 10], help="cutoffs for P/R/nDCG")
    common.add_argument("--rel-threshold", type=int, default=1, help="minimum grade counted as relevant")
    common.add_argument("--json", action="store_true", help="print JSON instead of a table")

    ev = sub.add_parser("eval", parents=[common], help="score one run")
    ev.add_argument("--run", required=True)
    ev.add_argument("--per-query", action="store_true", help="also print one row per query")

    cmp_ = sub.add_parser("compare", parents=[common], help="paired comparison of two runs")
    cmp_.add_argument("--run-a", required=True, help="baseline run")
    cmp_.add_argument("--run-b", required=True, help="candidate run")
    cmp_.add_argument("--metric", default="ndcg@10")
    cmp_.add_argument("--seed", type=int, default=0)
    cmp_.add_argument("--bootstrap-samples", type=int, default=2000)
    cmp_.add_argument("--permutations", type=int, default=10000)
    return parser


def _format_eval(result, names: list[str], per_query: bool) -> str:
    width = max(len(n) for n in names)
    lines = [f"queries evaluated: {len(result.per_query)}"]
    lines += [f"{name:<{width}}  {result.means[name]:.4f}" for name in names]
    for label, items in (
        ("skipped (no relevant docs)", result.skipped_no_relevant),
        ("missing from run (scored 0)", result.missing_from_run),
        ("in run but not judged (ignored)", result.unjudged_queries),
    ):
        if items:
            lines.append(f"{label}: {', '.join(items)}")
    if per_query:
        lines.append("")
        lines.append("query\t" + "\t".join(names))
        for qid, scores in result.per_query.items():
            lines.append(qid + "\t" + "\t".join(f"{scores[n]:.4f}" for n in names))
    return "\n".join(lines)


def _format_compare(c) -> str:
    pct = int(round(c.confidence * 100))
    kind = "exact" if c.exact else "sampled"
    return "\n".join(
        [
            f"metric: {c.metric}   queries: {c.queries}",
            f"run A mean: {c.mean_a:.4f}",
            f"run B mean: {c.mean_b:.4f}",
            f"B - A:      {c.mean_diff:+.4f}  ({pct}% bootstrap CI {c.ci_low:+.4f} .. {c.ci_high:+.4f})",
            f"p-value:    {c.p_value:.4f} (two-sided paired randomization, {kind})",
            f"per query:  B better {c.wins}, tied {c.ties}, A better {c.losses}",
        ]
    )


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    ks = tuple(sorted(set(args.k)))
    if any(k <= 0 for k in ks):
        print("error: --k values must be positive", file=sys.stderr)
        return 2
    try:
        qrels = parse_qrels(args.qrels)
        if args.command == "eval":
            run = parse_run(args.run)
            result = evaluate_run(qrels, run, ks, args.rel_threshold)
            out = json.dumps(result.to_dict(), indent=2) if args.json else _format_eval(
                result, metric_names(ks), args.per_query
            )
        else:
            comparison = compare_runs(
                qrels,
                parse_run(args.run_a),
                parse_run(args.run_b),
                metric=args.metric,
                ks=ks,
                rel_threshold=args.rel_threshold,
                seed=args.seed,
                bootstrap_samples=args.bootstrap_samples,
                permutations=args.permutations,
            )
            out = json.dumps(comparison.to_dict(), indent=2) if args.json else _format_compare(comparison)
    except (OSError, FormatError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(out)
    return 0
