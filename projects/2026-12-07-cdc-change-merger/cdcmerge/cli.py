"""Command-line entry point.

    python -m cdcmerge apply --events data/events.jsonl --snapshot data/state.csv \
        --key customer_id --out out/

Writes ``out/state.csv`` (input for the next run), ``out/table.csv`` (live rows) and
``out/report.json``. Exit code 0 on success, 2 when ``--fail-on-anomaly`` is set and
the batch had rejects or anomalies, 1 on usage or input errors.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from cdcmerge.events import read_events
from cdcmerge.merge import MODES, Snapshot, compact_tombstones, merge
from cdcmerge.snapshot_io import collect_columns, read_snapshot, write_state, write_table


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cdcmerge", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="command", required=True)
    a = sub.add_parser("apply", help="merge a CDC event batch into a snapshot")
    a.add_argument("--events", required=True, help="JSONL file of change events")
    a.add_argument("--snapshot", help="state CSV from the previous run (optional)")
    a.add_argument("--key", required=True, help="comma-separated key columns")
    a.add_argument("--out", required=True, help="output directory")
    a.add_argument("--mode", choices=MODES, default="lenient")
    a.add_argument("--partial-updates", action="store_true",
                   help="treat update 'after' images as sparse")
    a.add_argument("--tombstone-retention", type=int, default=None, metavar="N",
                   help="drop tombstones more than N LSNs behind the new watermark")
    a.add_argument("--fail-on-anomaly", action="store_true")
    return p


def build_report(result, parsed, before_wm, compacted) -> dict:
    changed = list(result.changed.values())
    return {
        "watermark_before": before_wm,
        "watermark_after": result.snapshot.watermark,
        "stats": dict(sorted(result.stats.items())),
        "net_changes": {k: changed.count(k) for k in ("insert", "update", "delete")},
        "live_rows": len(result.snapshot.live()),
        "tombstones": len(result.snapshot.tombstones()),
        "tombstones_compacted": compacted,
        "rejects": [{"line": r.line, "reason": r.reason} for r in parsed.rejects],
        "anomalies": [
            {"kind": a.kind, "key": list(a.key), "lsn": a.lsn, "line": a.line,
             "detail": a.detail, "applied": a.applied}
            for a in result.anomalies
        ],
    }


def run_apply(args) -> int:
    keys = [k.strip() for k in args.key.split(",") if k.strip()]
    if not keys:
        print("error: --key needs at least one column", file=sys.stderr)
        return 1
    try:
        if args.snapshot:
            snapshot, seed_cols = read_snapshot(args.snapshot, keys)
        else:
            snapshot, seed_cols = Snapshot(), list(keys)
        parsed = read_events(args.events, keys)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    result = merge(snapshot, parsed.events, mode=args.mode,
                   partial_updates=args.partial_updates)
    compacted = 0
    if args.tombstone_retention is not None:
        result.snapshot, compacted = compact_tombstones(result.snapshot,
                                                        args.tombstone_retention)

    os.makedirs(args.out, exist_ok=True)
    columns = collect_columns(result.snapshot, seed_cols)
    write_state(os.path.join(args.out, "state.csv"), result.snapshot, columns)
    write_table(os.path.join(args.out, "table.csv"), result.snapshot, columns)
    report = build_report(result, parsed, snapshot.watermark, compacted)
    with open(os.path.join(args.out, "report.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2)
        fh.write("\n")

    s = report["stats"]
    n = report["net_changes"]
    print(f"events={s.get('events', 0)} rejects={len(parsed.rejects)} "
          f"stale={s.get('stale', 0)} duplicate={s.get('duplicate', 0)} "
          f"anomalies={len(result.anomalies)} | insert={n['insert']} "
          f"update={n['update']} delete={n['delete']} | "
          f"watermark {report['watermark_before']} -> {report['watermark_after']}")
    if args.fail_on_anomaly and (parsed.rejects or result.anomalies):
        return 2
    return 0


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "apply":
        return run_apply(args)
    return 1  # pragma: no cover
