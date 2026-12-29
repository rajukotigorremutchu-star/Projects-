"""python -m chunkbench run --docs DIR --questions FILE [--strategy SPEC ...]

Exit codes: 0 ok, 1 a gate failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys

from chunkbench.chunkers import parse_strategy
from chunkbench.corpus import CorpusError, load_docs, load_questions
from chunkbench.evaluate import StrategyReport, evaluate, rank_reports

DEFAULT_STRATEGIES = (
    "fixed:size=60,overlap=0",
    "fixed:size=60,overlap=20",
    "sentence:size=60",
    "heading:size=60",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="chunkbench", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="compare chunking strategies on labeled questions")
    run.add_argument("--docs", required=True, help="directory of .md documents")
    run.add_argument("--questions", required=True, help="JSON Lines file of labeled questions")
    run.add_argument(
        "--strategy",
        action="append",
        help="kind:key=value,... (repeatable; default: %s)" % "; ".join(DEFAULT_STRATEGIES),
    )
    run.add_argument("-k", "--k", type=int, default=3, help="chunks retrieved per question (default 3)")
    run.add_argument("--min-hit", type=float, help="fail if any strategy's hit rate is below this (0-1)")
    run.add_argument("--max-context", type=float, help="fail if any strategy's mean context words exceed this")
    run.add_argument("--json", action="store_true", help="print a JSON report")
    return parser


def gate_failures(reports: list[StrategyReport], min_hit: float | None, max_context: float | None) -> list[str]:
    failures = []
    for r in reports:
        if min_hit is not None and r.hit_rate < min_hit:
            failures.append(f"{r.label}: hit rate {r.hit_rate:.0%} < {min_hit:.0%}")
        if max_context is not None and r.mean_context > max_context:
            failures.append(f"{r.label}: mean context {r.mean_context:.1f} words > {max_context:g}")
    return failures


def format_text(reports: list[StrategyReport], n_questions: int, n_docs: int) -> str:
    k = reports[0].k
    lines = [
        f"{n_questions} questions over {n_docs} documents, top {k} chunks per question",
        "",
        f"{'strategy':<28}{'chunks':>7}{'avg words':>10}{'hit@k':>7}{'coverage':>9}{'MRR':>7}{'context':>8}{'split':>7}",
    ]
    for r in reports:
        lines.append(
            f"{r.label:<28}{r.chunk_count:>7}{r.mean_chunk_words:>10.1f}{r.hit_rate:>7.0%}"
            f"{r.mean_coverage:>9.0%}{r.mrr:>7.2f}{r.mean_context:>8.1f}{r.split_rate:>7.0%}"
        )
    lines.append("")
    for r in reports:
        lines.append(f"misses {r.label}: {', '.join(r.misses) or 'none'}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        strategies = [parse_strategy(s) for s in (args.strategy or DEFAULT_STRATEGIES)]
        if args.k < 1:
            raise ValueError("--k must be >= 1")
        docs = load_docs(args.docs)
        questions = load_questions(args.questions, docs)
    except (CorpusError, ValueError) as exc:
        print(f"chunkbench: error: {exc}", file=sys.stderr)
        return 2
    reports = rank_reports([evaluate(s, docs, questions, args.k) for s in strategies])
    failures = gate_failures(reports, args.min_hit, args.max_context)
    if args.json:
        print(json.dumps({
            "questions": len(questions),
            "documents": len(docs),
            "strategies": [r.to_dict() for r in reports],
            "gate_failures": failures,
        }, indent=2))
    else:
        print(format_text(reports, len(questions), len(docs)))
        for f in failures:
            print(f"GATE FAILED {f}")
    return 1 if failures else 0
