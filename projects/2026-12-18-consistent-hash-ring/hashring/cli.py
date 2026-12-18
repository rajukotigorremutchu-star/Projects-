"""Command line: place keys, check balance, compare strategies under a change.

    python -m hashring place   data/cluster.json user:42 user:43 --replicas 2
    python -m hashring balance data/cluster.json data/keys.txt
    python -m hashring compare data/cluster.json data/keys.txt --add cache-e:1
    python -m hashring compare data/cluster.json data/keys.txt --remove cache-b --json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .analysis import balance, movement
from .strategies import STRATEGIES, build

WEIGHT_AWARE = {"ring", "rendezvous"}


def load_cluster(path: str | Path) -> tuple[dict[str, float], int]:
    """Read ``{"nodes": {name: weight}, "vnodes": int}``; vnodes defaults to 100."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    nodes = data.get("nodes")
    if not isinstance(nodes, dict) or not nodes:
        raise ValueError(f"{path}: 'nodes' must be a non-empty object of name -> weight")
    return {str(k): float(v) for k, v in nodes.items()}, int(data.get("vnodes", 100))


def load_keys(path: str | Path) -> list[str]:
    """One key per line; blank lines and lines starting with '#' are skipped."""
    keys = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            keys.append(line)
    if not keys:
        raise ValueError(f"{path}: no keys found")
    return keys


def _parse_add(spec: str) -> tuple[str, float]:
    name, _, weight = spec.partition(":")
    if not name:
        raise ValueError(f"--add needs NAME or NAME:WEIGHT, got {spec!r}")
    return name, float(weight) if weight else 1.0


def _selected(arg: str) -> list[str]:
    return list(STRATEGIES) if arg == "all" else [arg]


def cmd_place(args: argparse.Namespace) -> int:
    nodes, vnodes = load_cluster(args.cluster)
    strategy = build(args.strategy, nodes, vnodes)
    for key in args.keys:
        if args.replicas > 1:
            print(f"{key}\t{','.join(strategy.preference(key, args.replicas))}")
        else:
            print(f"{key}\t{strategy.place(key)}")
    return 0


def cmd_balance(args: argparse.Namespace) -> int:
    nodes, vnodes = load_cluster(args.cluster)
    keys = load_keys(args.keys)
    rows = {}
    for kind in _selected(args.strategy):
        result = balance(build(kind, nodes, vnodes), keys, weighted=kind in WEIGHT_AWARE)
        rows[kind] = {
            "counts": result.counts,
            "max_over_fair": round(result.max_over_fair, 4),
            "min_over_fair": round(result.min_over_fair, 4),
            "cv": round(result.cv, 4),
            "weights_used": kind in WEIGHT_AWARE,
        }
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    print(f"{len(keys)} keys over {len(nodes)} nodes")
    print(f"{'strategy':<11} {'max/fair':>8} {'min/fair':>8} {'cv':>7}  counts")
    for kind, row in rows.items():
        counts = " ".join(f"{n}={c}" for n, c in row["counts"].items())
        note = "" if row["weights_used"] else "  (ignores weights)"
        print(f"{kind:<11} {row['max_over_fair']:>8.3f} {row['min_over_fair']:>8.3f} "
              f"{row['cv']:>7.3f}  {counts}{note}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    nodes, vnodes = load_cluster(args.cluster)
    keys = load_keys(args.keys)
    rows = {}
    for kind in _selected(args.strategy):
        before = build(kind, nodes, vnodes)
        if args.add:
            after = before.with_node(*_parse_add(args.add))
        else:
            after = before.without_node(args.remove)
        result = movement(before, after, keys, weighted=kind in WEIGHT_AWARE)
        rows[kind] = {
            "moved": result.moved,
            "moved_fraction": round(result.moved_fraction, 4),
            "minimum": result.minimum,
            "excess": result.excess,
            "top_flows": [
                {"from": a, "to": b, "keys": n}
                for (a, b), n in sorted(result.flows.items(), key=lambda f: (-f[1], f[0]))[:3]
            ],
        }
    change = f"add {args.add}" if args.add else f"remove {args.remove}"
    if args.json:
        print(json.dumps({"change": change, "keys": len(keys), "strategies": rows}, indent=2))
    else:
        print(f"{change}: {len(keys)} keys")
        print(f"{'strategy':<11} {'moved':>6} {'moved%':>7} {'minimum':>8} {'excess':>7}")
        for kind, row in rows.items():
            print(f"{kind:<11} {row['moved']:>6} {row['moved_fraction']:>7.1%} "
                  f"{row['minimum']:>8} {row['excess']:>7}")
    if args.max_excess is not None:
        worst = max(row["excess"] / len(keys) for row in rows.values())
        if worst > args.max_excess:
            print(f"FAIL: excess movement {worst:.1%} > {args.max_excess:.1%}", file=sys.stderr)
            return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="hashring", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    choices = ["all", *STRATEGIES]

    p = sub.add_parser("place", help="show the owning node(s) for keys")
    p.add_argument("cluster")
    p.add_argument("keys", nargs="+")
    p.add_argument("--strategy", choices=list(STRATEGIES), default="ring")
    p.add_argument("--replicas", type=int, default=1)
    p.set_defaults(func=cmd_place)

    p = sub.add_parser("balance", help="keys per node vs. weighted fair share")
    p.add_argument("cluster")
    p.add_argument("keys")
    p.add_argument("--strategy", choices=choices, default="all")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_balance)

    p = sub.add_parser("compare", help="keys moved when a node is added or removed")
    p.add_argument("cluster")
    p.add_argument("keys")
    change = p.add_mutually_exclusive_group(required=True)
    change.add_argument("--add", metavar="NAME[:WEIGHT]")
    change.add_argument("--remove", metavar="NAME")
    p.add_argument("--strategy", choices=choices, default="all")
    p.add_argument("--max-excess", type=float, metavar="FRACTION",
                   help="exit 1 if any strategy moves more than this fraction above the minimum")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_compare)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, KeyError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
