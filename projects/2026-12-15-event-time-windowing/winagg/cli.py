"""Command line: aggregate a JSON Lines event file into windowed results.

Exit codes: 0 ok, 1 ``--strict`` and some lines were rejected or events dropped,
2 bad arguments or unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys

from winagg.engine import WindowAggregator
from winagg.io import format_timestamp, parse_duration, read_events
from winagg.windows import hopping


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="winagg", description=__doc__.splitlines()[0])
    parser.add_argument("events", help="JSON Lines file, or - for stdin")
    parser.add_argument("--window", required=True, help="window size, e.g. 5m")
    parser.add_argument("--slide", help="hop between window starts (default: tumbling)")
    parser.add_argument("--max-delay", default="0", help="watermark lag behind max event time")
    parser.add_argument("--lateness", default="0", help="how long fired windows accept late events")
    parser.add_argument("--time-field", default="ts")
    parser.add_argument("--key-field", default="key")
    parser.add_argument("--value-field", default="value")
    parser.add_argument("--out", help="write emissions as JSON Lines here (default: stdout)")
    parser.add_argument("--dropped", help="write dropped late events as JSON Lines here")
    parser.add_argument("--iso", action="store_true", help="add ISO-8601 window bounds to emissions")
    parser.add_argument("--strict", action="store_true", help="exit 1 on rejected lines or dropped events")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        size = parse_duration(args.window)
        slide = parse_duration(args.slide) if args.slide else size
        windows = hopping(size, slide)
        engine = WindowAggregator(windows, parse_duration(args.max_delay), parse_duration(args.lateness))
    except ValueError as exc:
        print(f"winagg: {exc}", file=sys.stderr)
        return 2
    try:
        if args.events == "-":
            events, rejects = read_events(sys.stdin, args.time_field, args.key_field, args.value_field)
        else:
            with open(args.events, encoding="utf-8") as handle:
                events, rejects = read_events(handle, args.time_field, args.key_field, args.value_field)
    except OSError as exc:
        print(f"winagg: cannot read {args.events}: {exc.strerror}", file=sys.stderr)
        return 2

    emissions = engine.run(events)
    lines = []
    for emission in emissions:
        row = emission.to_dict()
        if args.iso:
            row["window_start_iso"] = format_timestamp(emission.window.start)
            row["window_end_iso"] = format_timestamp(emission.window.end)
        lines.append(json.dumps(row, sort_keys=True))
    _write(args.out, lines)
    if args.dropped:
        _write(args.dropped, [json.dumps({
            "ts": d.event.ts, "key": d.event.key, "value": d.event.value,
            "window_start": d.window.start, "window_end": d.window.end,
            "watermark": d.watermark, "reason": d.reason}, sort_keys=True)
            for d in engine.dropped])

    s = engine.stats
    summary = (f"{windows.describe()}, max delay {engine.max_delay}s, lateness {engine.allowed_lateness}s: "
               f"{s.events} events, {len(rejects)} rejected lines, {s.on_time} on-time results, "
               f"{s.late_updates} late updates, {s.dropped} dropped, peak {s.peak_open_windows} open windows")
    print(summary, file=sys.stderr)
    for reject in rejects:
        print(f"  line {reject.line}: {reject.reason}", file=sys.stderr)
    if args.strict and (rejects or s.dropped):
        return 1
    return 0


def _write(path, lines) -> None:
    text = "".join(line + "\n" for line in lines)
    if path:
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
