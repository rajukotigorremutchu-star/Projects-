"""Command line entry point: ``python -m tracelint TRACES.jsonl [options]``.

Exit codes: 0 clean (or below ``--fail-on``), 1 findings at or above
``--fail-on``, 2 bad invocation or unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys

from tracelint.lint import Report, lint_runs, should_fail
from tracelint.rules import Config
from tracelint.trace import load_tool_specs, load_traces


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tracelint", description="Lint LLM agent run traces (JSONL).")
    p.add_argument("traces", help="JSONL trace file")
    p.add_argument("--tools", help="JSON tool spec file (enables TL012/TL013)")
    p.add_argument("--max-tool-calls", type=int, default=20)
    p.add_argument("--repeat-threshold", type=int, default=3)
    p.add_argument("--cycle-max-period", type=int, default=4)
    p.add_argument("--cycle-min-repeats", type=int, default=3)
    p.add_argument("--token-budget", type=int)
    p.add_argument("--cost-budget", type=float)
    p.add_argument("--price-in", type=float, default=0.0, help="price per 1k input tokens")
    p.add_argument("--price-out", type=float, default=0.0, help="price per 1k output tokens")
    p.add_argument("--disable", action="append", default=[], help="rule id or name to skip (repeatable)")
    p.add_argument("--fail-on", choices=("error", "warning", "never"), default="error")
    p.add_argument("--json", action="store_true", help="print a JSON report")
    return p


def format_text(report: Report) -> str:
    lines = []
    for e in report.load_errors:
        lines.append(f"line {e.line}: load-error: {e.message}")
    for f in report.findings:
        where = f"seq {f.seq}" if f.seq is not None else "run"
        lines.append(f"{f.run_id} [{where}] {f.severity} {f.rule} {f.name}: {f.message}")
    c = report.counts()
    clean = report.clean_runs()
    lines.append("")
    lines.append(f"{len(report.runs)} runs, {len(clean)} clean, "
                 f"{c['error']} errors, {c['warning']} warnings, {c['load_error']} load errors")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        runs, load_errors = load_traces(args.traces)
        specs = load_tool_specs(args.tools) if args.tools else None
    except (OSError, ValueError, KeyError) as exc:
        print(f"tracelint: cannot read input: {exc}", file=sys.stderr)
        return 2
    config = Config(
        max_tool_calls=args.max_tool_calls,
        repeat_threshold=args.repeat_threshold,
        cycle_max_period=args.cycle_max_period,
        cycle_min_repeats=args.cycle_min_repeats,
        token_budget=args.token_budget,
        cost_budget=args.cost_budget,
        price_in_per_1k=args.price_in,
        price_out_per_1k=args.price_out,
        tool_specs=specs,
    )
    report = lint_runs(runs, config, load_errors, disabled=set(args.disable))
    print(json.dumps(report.as_dict(), indent=2) if args.json else format_text(report))
    return 1 if should_fail(report, args.fail_on) else 0
