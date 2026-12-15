# winagg — event-time window aggregation with watermarks and allowed lateness

## Problem

Event streams (checkouts, clicks, sensor readings) arrive out of order: a
phone reconnects, a batch of retries lands, a partition lags. Grouping by
arrival time gives the wrong totals, while grouping by event time raises two
questions a simple `GROUP BY` cannot answer: when is a window "done" so its
result can be published, and what happens to events that show up after that?

`winagg` is a small, dependency-free engine that answers both explicitly. It
aggregates count, sum, min, max and mean per key over tumbling or hopping
event-time windows, publishes each window when a watermark passes its end,
re-publishes corrected totals for late events within an allowed lateness, and
puts anything later into a dropped side output instead of losing it silently.

## Architecture

```
winagg/
  windows.py   Window [start, end) and HoppingWindows (tumbling = slide == size),
               aligned to an offset; assign(ts) returns every window holding ts
  engine.py    WindowAggregator: per (key, window) state, bounded
               out-of-orderness watermark, on_time / late_update emissions,
               dropped side output, purge after end + allowed lateness, stats
  io.py        JSON Lines reader (epoch or ISO-8601 with offset), line-numbered
               rejects, duration parsing (30s, 5m, 1h, 1d)
  cli.py       python -m winagg: emissions and dropped events as JSON Lines
data/
  checkouts.jsonl          21 out-of-order checkout events for two stores
  expected_emissions.jsonl output for --window 5m --max-delay 1m --lateness 5m --iso
```

Lifecycle of one (key, window):

| Watermark position | Event for this window | Result |
|---|---|---|
| before `end` | accumulated | nothing yet |
| reaches `end` | | one `on_time` emission (trigger `watermark`) |
| `end` to `end + lateness` | accumulated | `late_update` with the new totals |
| reaches `end + lateness` | | state purged |
| after that | not accumulated | recorded in `dropped` |
| end of input | | unfired windows emit `on_time` (trigger `end_of_input`) |

The watermark is `max event time seen - max_delay` and never moves backwards.

## Setup

```bash
cd projects/2026-12-15-event-time-windowing
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 43 passed
```

## Usage

```bash
python -m winagg data/checkouts.jsonl --window 5m --max-delay 1m --lateness 5m \
    --iso --dropped dropped.jsonl
```

stderr summary for the sample:

```
tumbling 300s, max delay 60s, lateness 300s: 19 events, 2 rejected lines, 8 on-time results, 2 late updates, 2 dropped, peak 5 open windows
  line 16: 'value' must be a number
  line 19: timestamp '2026-12-15 09:15:00' has no UTC offset
```

One emission per line on stdout (or `--out FILE`), for example the late
update for store-north's 09:00 window after an event stamped 09:04:30 arrived
behind a 09:09:15 event:

```json
{"count": 4, "key": "store-north", "kind": "late_update", "max": 41.0, "mean": 21.0125, "min": 8.25, "sum": 84.05, "trigger": "late_event", "watermark": 1797325695, "window_end": 1797325500, "window_end_iso": "2026-12-15T09:05:00Z", "window_start": 1797325200, "window_start_iso": "2026-12-15T09:00:00Z"}
```

Other options: `--slide 1m` for hopping windows, `--time-field/--key-field/--value-field`
for other schemas, `-` to read stdin, and `--strict` to exit 1 when any line is
rejected or event dropped (exit 2 is reserved for bad arguments or unreadable
files).

From Python:

```python
from winagg.engine import Event, WindowAggregator
from winagg.windows import tumbling

agg = WindowAggregator(tumbling(60), max_delay=10, allowed_lateness=30)
for emission in agg.run([Event(5, "a", 1.0), Event(75, "a", 3.0), Event(55, "a", 4.0)]):
    print(emission.to_dict())
```

## Design decisions

- **Explicit late updates instead of silent corrections.** A downstream table
  keyed by (key, window) can upsert each emission; the `kind` field tells a
  consumer whether a number may still change.
- **Dropped events are data.** They are kept with the window and watermark at
  the time, so the right lateness setting can be chosen from evidence.
- **Bounded out-of-orderness watermark.** One number (`max_delay`) trades
  latency for completeness; it is the simplest strategy that is easy to reason
  about and test.
- **Half-open windows, integer seconds.** No double counting at boundaries and
  no float time arithmetic; fractional-second timestamps are rejected rather
  than rounded.
- **Deterministic emission order** (window end, start, key) so output files can
  be diffed, as the regression test does.
- `dropped` and `stats.dropped` count per (event, window): with hopping
  windows one late event can be dropped from several windows.

## Limitations

- Single process, in memory, no checkpointing: a restart loses open windows.
- The watermark is global, not per key or per source partition, so one fast
  key can make another key's events late.
- Only count, sum, min, max and mean; no percentiles, distinct counts or
  session windows.
- Late updates re-emit the full aggregate; there are no retractions for
  consumers that cannot upsert.
- Timestamps must carry a UTC offset and whole seconds.
- Tested only with Python 3.13 on the small sample and unit cases here; no
  throughput or memory measurements were made.
