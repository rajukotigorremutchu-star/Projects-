"""Command line interface.

  python -m retrysim compare SCENARIO [--policy NAME ...] [--json]
                     [--max-amplification X] [--min-success Y] [--max-overload-seconds N]
  python -m retrysim run SCENARIO --policy NAME [--bucket SECONDS] [--json]

Exit codes: 0 ok, 1 a CI gate failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys

from .simulate import SimResult, compare, load_scenario, simulate


def _fmt(v, spec):
    return "-" if v is None else format(v, spec)


def format_table(results: list[SimResult]) -> str:
    head = f"{'policy':<22}{'success':>8}{'amplif':>8}{'peak':>6}{'overS':>6}{'p50':>7}{'p99':>7}{'recov':>7}{'brkRej':>8}{'budDen':>8}"
    lines = [head]
    for r in results:
        lines.append(
            f"{r.policy:<22}{r.success_rate:>8.1%}{r.amplification:>8.2f}{r.peak_load:>6}"
            f"{r.overload_seconds:>6}{_fmt(r.latency_p50, '.2f'):>7}{_fmt(r.latency_p99, '.2f'):>7}"
            f"{_fmt(r.recovery_seconds, '.0f'):>7}{r.breaker_rejections:>8}{r.budget_denials:>8}"
        )
    return "\n".join(lines)


def format_timeline(r: SimResult, capacity: float, bucket: int = 5) -> str:
    """One row per ``bucket`` seconds: mean attempts/s vs capacity and request success."""
    lines = [f"{'t':>5}  {'load/s':>7}  {'success':>7}  load bar (| = capacity)"]
    width = 40
    peak = max(max(r.load_by_second, default=0), capacity)
    cap_col = int(round(capacity / peak * width))
    n = max(len(r.load_by_second), len(r.success_by_second))
    for s in range(0, n, bucket):
        loads = r.load_by_second[s:s + bucket]
        mean = sum(loads) / len(loads) if loads else 0.0
        succ = [v for v in r.success_by_second[s:s + bucket] if v is not None]
        sr = sum(succ) / len(succ) if succ else None
        filled = int(round(mean / peak * width))
        bar = "".join("#" if i < filled else " " for i in range(width + 1))
        bar = bar[:cap_col] + "|" + bar[cap_col + 1:]
        lines.append(f"{s:>5}  {mean:>7.1f}  {_fmt(sr, '>7.1%'):>7}  {bar.rstrip()}")
    return "\n".join(lines)


def _gates(args, results: list[SimResult]) -> list[str]:
    failed = []
    for r in results:
        if args.max_amplification is not None and r.amplification > args.max_amplification:
            failed.append(f"{r.policy}: amplification {r.amplification:.2f} > {args.max_amplification}")
        if args.min_success is not None and r.success_rate < args.min_success:
            failed.append(f"{r.policy}: success {r.success_rate:.3f} < {args.min_success}")
        if args.max_overload_seconds is not None and r.overload_seconds > args.max_overload_seconds:
            failed.append(f"{r.policy}: overload seconds {r.overload_seconds} > {args.max_overload_seconds}")
    return failed


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="retrysim", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("compare", help="simulate several policies on one scenario")
    c.add_argument("scenario")
    c.add_argument("--policy", action="append", help="policy name (repeatable); default all")
    c.add_argument("--json", action="store_true")
    c.add_argument("--max-amplification", type=float)
    c.add_argument("--min-success", type=float)
    c.add_argument("--max-overload-seconds", type=int)
    r = sub.add_parser("run", help="simulate one policy and print a timeline")
    r.add_argument("scenario")
    r.add_argument("--policy", required=True)
    r.add_argument("--bucket", type=int, default=5)
    r.add_argument("--json", action="store_true")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        scenario = load_scenario(args.scenario)
        if args.cmd == "run":
            result = simulate(scenario, scenario.policy(args.policy))
            if args.json:
                d = result.summary()
                d["load_by_second"] = result.load_by_second
                print(json.dumps(d, indent=2))
            else:
                print(format_table([result]))
                print()
                print(format_timeline(result, scenario.capacity, args.bucket))
            return 0
        results = compare(scenario, args.policy)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"retrysim: error: {e}", file=sys.stderr)
        return 2
    failed = _gates(args, results)
    if args.json:
        print(json.dumps({"results": [r.summary() for r in results], "gate_failures": failed}, indent=2))
    else:
        print(format_table(results))
        for f in failed:
            print(f"GATE FAILED {f}")
    return 1 if failed else 0
