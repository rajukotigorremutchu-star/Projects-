"""Command line interface: ``python -m ctxpack pack request.json --budget 800``."""

from __future__ import annotations

import argparse
import json
import sys

from .packer import BudgetError, PackResult, pack
from .request import RequestError, load_request


def format_report(result: PackResult) -> str:
    lines = [
        f"budget {result.budget}, reserved for output {result.reserve_output}, "
        f"limit {result.limit}, used {result.used} ({result.limit - result.used} spare)",
        "",
        f"{'status':<10} {'id':<12} {'kind':<9} {'priority':>8} {'tokens':>6}  reason",
    ]
    for d in result.decisions:
        prio = "pinned" if d.item.pinned else f"{d.item.priority:.2f}"
        lines.append(
            f"{d.status:<10} {d.item.id:<12} {d.item.kind:<9} {prio:>8} {d.tokens:>6}  {d.reason}"
        )
    kept = sum(1 for d in result.decisions if d.kept)
    lines.append("")
    lines.append(f"kept {kept} of {len(result.decisions)} items")
    return "\n".join(lines)


def result_to_dict(result: PackResult) -> dict:
    return {
        "budget": result.budget,
        "reserve_output": result.reserve_output,
        "limit": result.limit,
        "used": result.used,
        "decisions": [
            {
                "id": d.item.id,
                "kind": d.item.kind,
                "status": d.status,
                "tokens": d.tokens,
                "reason": d.reason,
            }
            for d in result.decisions
        ],
        "messages": result.to_messages(),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ctxpack", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("pack", help="pack a request into a token budget")
    p.add_argument("request", help="JSON file with system, messages and documents")
    p.add_argument("--budget", type=int, required=True, help="context window in tokens")
    p.add_argument("--reserve", type=int, default=0, help="tokens kept free for the answer")
    p.add_argument("--overhead", type=int, default=4, help="tokens charged per kept item")
    p.add_argument("--min-truncated", type=int, default=24, help="smallest useful truncated document")
    p.add_argument("--dedup", type=float, default=None, help="Jaccard threshold for near-duplicate documents")
    p.add_argument("--history-priority", type=float, default=0.5, help="priority of older chat messages")
    p.add_argument("--format", choices=["text", "json", "messages"], default="text")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        items = load_request(args.request, args.history_priority)
        result = pack(
            items,
            args.budget,
            reserve_output=args.reserve,
            overhead=args.overhead,
            min_truncated_tokens=args.min_truncated,
            dedup_threshold=args.dedup,
        )
    except BudgetError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (RequestError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "text":
        print(format_report(result))
    elif args.format == "json":
        print(json.dumps(result_to_dict(result), indent=2))
    else:
        print(json.dumps(result.to_messages(), indent=2))
    return 0
