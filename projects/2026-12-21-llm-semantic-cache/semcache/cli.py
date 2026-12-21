"""Command line interface: python -m semcache.

  replay LOG   replay a labeled request log at one threshold
  sweep LOG    replay at several thresholds and recommend one

Exit codes: 0 ok, 1 gate failed (false-hit rate over budget, or no threshold
within budget), 2 bad input.
"""
from __future__ import annotations

import argparse
import json
import sys

from semcache.replay import ReplayReport, load_log, replay, sweep


def _thresholds(text: str) -> list[float]:
    try:
        values = [float(x) for x in text.split(",") if x.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    if not values or any(not 0 < v <= 1 for v in values):
        raise argparse.ArgumentTypeError("thresholds must be in (0, 1]")
    return values


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="semcache", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("log", help="JSON Lines request log (t, prompt, intent[, namespace])")
    common.add_argument("--ttl", type=float, default=None, help="entry lifetime in log time units")
    common.add_argument("--capacity", type=int, default=None, help="max entries (LRU eviction)")
    common.add_argument("--no-guards", action="store_true", help="disable number/quote/negation guards")
    common.add_argument("--json", action="store_true", help="print JSON instead of text")

    r = sub.add_parser("replay", parents=[common], help="replay at one threshold")
    r.add_argument("--threshold", type=float, default=0.8)
    r.add_argument(
        "--fail-above", type=float, default=None, metavar="RATE",
        help="exit 1 if the false-hit rate is above RATE",
    )

    s = sub.add_parser("sweep", parents=[common], help="compare thresholds")
    s.add_argument("--thresholds", type=_thresholds, default=_thresholds("0.5,0.6,0.7,0.75,0.8,0.85,0.9,0.95"))
    s.add_argument("--max-false-hit-rate", type=float, default=0.0)
    return p


def _row(r: ReplayReport) -> str:
    return (
        f"{r.threshold:>9.2f} {r.hits:>5} {r.hit_rate:>8.1%} {r.exact_hits:>6} {r.semantic_hits:>8} "
        f"{r.false_hits:>6} {r.false_hit_rate:>8.1%} {r.missed_reuse:>7} {r.guard_saves:>6}"
    )


HEADER = f"{'threshold':>9} {'hits':>5} {'hit_rate':>8} {'exact':>6} {'semantic':>8} {'false':>6} {'false_%':>8} {'missed':>7} {'saves':>6}"


def _print_report(r: ReplayReport) -> None:
    print(f"requests       {r.requests}")
    print(f"llm calls      {r.llm_calls}")
    print(f"hits           {r.hits} ({r.hit_rate:.1%}): {r.exact_hits} exact, {r.semantic_hits} semantic")
    print(f"false hits     {r.false_hits} ({r.false_hit_rate:.1%} of hits)")
    print(f"missed reuse   {r.missed_reuse}")
    print(f"guard blocks   {r.guard_blocks} ({r.guard_saves} prevented a wrong answer)")
    if r.evictions or r.expirations:
        print(f"evicted        {r.evictions} (capacity), {r.expirations} (ttl)")
    for ex in r.false_hit_examples:
        print(f"  FALSE HIT t={ex['t']:g} score={ex['score']}: {ex['prompt']!r} [{ex['intent']}]")
        print(f"            served from {ex['served_from']!r} [{ex['served_intent']}]")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        requests = load_log(args.log)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    opts = dict(ttl=args.ttl, capacity=args.capacity, guards=not args.no_guards)

    if args.command == "replay":
        try:
            report = replay(requests, threshold=args.threshold, **opts)
        except ValueError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(report.to_dict(), indent=2))
        else:
            _print_report(report)
        if args.fail_above is not None and report.false_hit_rate > args.fail_above:
            print(f"FAIL: false-hit rate {report.false_hit_rate:.1%} > {args.fail_above:.1%}", file=sys.stderr)
            return 1
        return 0

    reports, best = sweep(requests, args.thresholds, args.max_false_hit_rate, **opts)
    if args.json:
        print(json.dumps(
            {"reports": [r.to_dict() for r in reports], "recommended": best.threshold if best else None},
            indent=2,
        ))
    else:
        print(HEADER)
        for r in reports:
            print(_row(r) + ("  <- recommended" if r is best else ""))
    if best is None:
        print(f"FAIL: no threshold keeps false-hit rate <= {args.max_false_hit_rate:.1%}", file=sys.stderr)
        return 1
    return 0
