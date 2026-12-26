"""Command line interface.

    python -m walkv put DIR KEY VALUE
    python -m walkv get DIR KEY
    python -m walkv del DIR KEY
    python -m walkv dump DIR
    python -m walkv load DIR WORKLOAD.jsonl
    python -m walkv inspect DIR [--json]        scan the log, change nothing
    python -m walkv recover DIR [--strict]      open (and repair) the store
    python -m walkv compact DIR
    python -m walkv crashtest WORKLOAD.jsonl [--flips N] [--seed S] [--json]

Exit codes: 0 ok, 1 crashtest failure, key not found (get), or mid-log
corruption found by inspect/recover
(or --strict refusing to open), 2 usage or input error.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .crash import load_workload, run_all
from .record import PUT, scan
from .store import WAL_NAME, CorruptionError, Store


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="walkv", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, args in [("put", ["key", "value"]), ("get", ["key"]), ("del", ["key"]),
                       ("dump", []), ("compact", []), ("load", ["workload"])]:
        sp = sub.add_parser(name)
        sp.add_argument("dir")
        for a in args:
            sp.add_argument(a)
    sp = sub.add_parser("inspect")
    sp.add_argument("dir")
    sp.add_argument("--json", action="store_true")
    sp = sub.add_parser("recover")
    sp.add_argument("dir")
    sp.add_argument("--strict", action="store_true")
    sp = sub.add_parser("crashtest")
    sp.add_argument("workload")
    sp.add_argument("--flips", type=int, default=200)
    sp.add_argument("--seed", type=int, default=7)
    sp.add_argument("--json", action="store_true")
    return p


def _inspect(directory: str, as_json: bool) -> int:
    path = os.path.join(directory, WAL_NAME)
    data = open(path, "rb").read() if os.path.exists(path) else b""
    r = scan(data)
    if as_json:
        print(json.dumps({
            "size": r.size, "records": len(r.records), "good_end": r.good_end,
            "stop": r.stop, "stop_detail": r.stop_detail,
            "discarded_bytes": r.discarded_bytes, "later_valid": r.later_valid,
            "last_seq": r.records[-1].seq if r.records else 0}, indent=2))
    else:
        for rec in r.records:
            ops = ", ".join(f"{'put' if o.kind == PUT else 'del'} {o.key}" for o in rec.ops)
            print(f"@{rec.offset:<6} seq {rec.seq:<4} {ops}")
        print(f"{len(r.records)} records, {r.size} bytes, stop: {r.stop}"
              + (f" at byte {r.good_end} ({r.stop_detail})" if not r.clean else ""))
        if r.later_valid:
            print(f"MID-LOG CORRUPTION: {len(r.later_valid)} valid record(s) after "
                  f"the damage at offsets {r.later_valid}")
    return 1 if r.mid_log_corruption else 0


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.cmd == "crashtest":
            summaries = run_all(load_workload(args.workload), args.flips, args.seed)
            if args.json:
                print(json.dumps([s.to_dict() for s in summaries], indent=2))
            else:
                for s in summaries:
                    stops = ", ".join(f"{k}={v}" for k, v in sorted(s.stops.items()))
                    print(f"{s.name:<17} {'PASS' if s.ok else 'FAIL'}  "
                          f"{s.cases} cases  stops: {stops}"
                          + (f"  mid-log reports: {s.mid_log_reports}"
                             if s.name == "bitflip" else ""))
                    for f in s.failures[:10]:
                        print(f"  - {f}")
            return 0 if all(s.ok for s in summaries) else 1
        if args.cmd == "inspect":
            return _inspect(args.dir, args.json)
        strict = getattr(args, "strict", False)
        with Store(args.dir, strict=strict) as store:
            rep = store.report
            if args.cmd == "recover":
                print(json.dumps(rep.to_dict(), indent=2))
                return 1 if rep.mid_log_corruption else 0
            if rep.truncated_bytes:
                print(f"recovered: dropped {rep.truncated_bytes} untrusted byte(s) "
                      f"({rep.stop})", file=sys.stderr)
            if args.cmd == "put":
                print(store.put(args.key, args.value))
            elif args.cmd == "del":
                print(store.delete(args.key))
            elif args.cmd == "get":
                value = store.get(args.key)
                if value is None:
                    print(f"{args.key}: not found", file=sys.stderr)
                    return 1
                print(value)
            elif args.cmd == "dump":
                for k, v in store.items():
                    print(f"{k}\t{v}")
            elif args.cmd == "load":
                for ops in load_workload(args.workload):
                    store.write_batch(ops)
                print(f"loaded up to seq {store.seq}, {len(store)} keys")
            elif args.cmd == "compact":
                print(f"reclaimed {store.compact()} log bytes at seq {store.seq}")
        return 0
    except CorruptionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
