"""Command-line interface.

    python -m dagrun check  tasks.json
    python -m dagrun order  tasks.json [--target NAME ...]
    python -m dagrun levels tasks.json [--target NAME ...]
    python -m dagrun critical-path tasks.json [--target NAME ...]
    python -m dagrun plan   tasks.json [--target NAME ...]
    python -m dagrun run    tasks.json [--target NAME ...] [--force]

Paths in the task file are relative to the task file's folder. State is kept in
`.dagrun-state.json` next to it unless `--state` is given.

Exit codes: 0 ok, 1 a task failed (run) or something is stale (plan --check),
2 invalid task file.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dagrun.graph import GraphError, TaskGraph
from dagrun.incremental import State, plan, run


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dagrun", description="Incremental task-graph runner")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("check", "order", "levels", "critical-path", "plan", "run"):
        sp = sub.add_parser(name)
        sp.add_argument("taskfile", type=Path)
        sp.add_argument("--target", action="append", default=None, help="limit to these tasks and their deps")
        sp.add_argument("--state", type=Path, default=None, help="state file (default: .dagrun-state.json)")
        if name == "plan":
            sp.add_argument("--check", action="store_true", help="exit 1 if anything is stale")
        if name == "run":
            sp.add_argument("--force", action="store_true", help="rerun every selected task")
    return p


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    out = sys.stdout
    try:
        graph = TaskGraph.load(args.taskfile)
        if args.target:
            graph.closure(args.target)  # validate target names early
    except GraphError as exc:
        for problem in exc.problems:
            print(f"error: {problem}", file=sys.stderr)
        return 2
    root = args.taskfile.resolve().parent
    state_path = args.state or root / ".dagrun-state.json"

    if args.cmd == "check":
        print(f"ok: {len(graph.tasks)} tasks, no cycles", file=out)
    elif args.cmd == "order":
        for name in graph.topological_order(args.target):
            print(name, file=out)
    elif args.cmd == "levels":
        for i, wave in enumerate(graph.levels(args.target), 1):
            print(f"{i}: {' '.join(wave)}", file=out)
    elif args.cmd == "critical-path":
        path, total = graph.critical_path(args.target)
        print(f"{' -> '.join(path)}  ({total:g}s)", file=out)
    elif args.cmd == "plan":
        items = plan(graph, root, State.load(state_path), args.target)
        for item in items:
            mark = "RUN " if item.stale else "skip"
            why = f"  ({'; '.join(item.reasons)})" if item.reasons else ""
            print(f"{mark} {item.name}{why}", file=out)
        stale = sum(i.stale for i in items)
        print(f"{stale} of {len(items)} tasks stale", file=out)
        if args.check and stale:
            return 1
    elif args.cmd == "run":
        results = run(graph, root, state_path, args.target, force=args.force)
        for r in results:
            extra = r.detail or "; ".join(r.reasons)
            print(f"{r.status:<8} {r.name}" + (f"  ({extra})" if extra else ""), file=out)
        counts = {s: sum(r.status == s for r in results) for s in ("ran", "skipped", "failed", "blocked")}
        print(", ".join(f"{v} {k}" for k, v in counts.items()), file=out)
        if counts["failed"] or counts["blocked"]:
            return 1
    return 0
