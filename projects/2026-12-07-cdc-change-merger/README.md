# cdcmerge — apply CDC change logs to table snapshots with LSN ordering and tombstones

## Problem

Change-data-capture tools (Debezium, database log readers, outbox relays) emit a stream
of create/update/delete events per row. Turning that stream into a current table is
easy until delivery gets messy: events arrive out of order, a batch is replayed after a
crash, the same event shows up twice, a delete is followed by a late update that
should *not* bring the row back, or the source sends an update for a row the target
never saw. `cdcmerge` is a small, dependency-free merger that applies a batch of
change events to a stored snapshot deterministically, makes re-runs idempotent, and
reports every event it skipped or had doubts about instead of silently guessing.

## Architecture

```
cdcmerge/
  events.py       JSONL envelope -> ChangeEvent; validation; line-numbered rejects
  merge.py        LSN-ordered per-key merge, tombstones, anomalies, net changes, compaction
  snapshot_io.py  state CSV (rows + _lsn + _deleted) and table CSV (live rows only)
  cli.py          `python -m cdcmerge apply` -> state.csv, table.csv, report.json
data/
  customers_state.csv  6-row prior state (one tombstone), watermark 1020
  events.jsonl         15-line batch exercising every rule below
```

Each run is: **parse → sort by LSN → merge per key → (optional) compact tombstones →
write state, table and report**.

Merge rules, for each event in LSN order (ties broken by input line):

| Situation | Result |
|-----------|--------|
| `lsn <=` stored LSN for that key | **stale**, skipped (replays, late arrivals) |
| same key and LSN already seen in this batch, identical payload | **duplicate**, skipped |
| same key and LSN, different payload | **conflicting_duplicate** anomaly, first line wins |
| `c` on a live row | `create_on_existing` anomaly |
| `u` on a missing or deleted row | `update_on_missing` anomaly |
| `d` on a missing or deleted row | `delete_on_missing` anomaly |
| `before` image disagrees with stored row | `before_image_mismatch` anomaly, listing columns |

In `lenient` mode (default) anomalies are reported and applied (`c`/`u` act as
upserts, `d` writes a tombstone). In `strict` mode they are reported and skipped.

Deletes leave a **tombstone**: the key stays in the state file with `_deleted=1` and
the delete's LSN, so an older update that arrives later is recognised as stale.

## Setup

```bash
cd projects/2026-12-07-cdc-change-merger
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package itself is stdlib only
python -m pytest -q               # 30 passed
```

Requires Python 3.10+.

## Usage

```bash
python -m cdcmerge apply \
  --events data/events.jsonl \
  --snapshot data/customers_state.csv \
  --key customer_id \
  --out out/
```

Output on the sample data:

```
events=13 rejects=2 stale=2 duplicate=1 anomalies=4 | insert=3 update=3 delete=1 | watermark 1020 -> 1031
```

- `out/table.csv`: the 7 live customers, data columns only.
- `out/state.csv`: all 10 known keys with `_lsn`/`_deleted`; pass it as `--snapshot`
  next time. Re-running the same batch against it changes nothing.
- `out/report.json`: watermarks, counters, net inserts/updates/deletes, rejects with
  line numbers and every anomaly with key, LSN, line and whether it was applied.

Other options:

| Flag | Effect |
|------|--------|
| `--key a,b` | composite key |
| `--mode strict` | skip anomalous events instead of applying them |
| `--partial-updates` | treat `after` of updates as sparse; missing columns keep old values |
| `--tombstone-retention N` | drop tombstones whose LSN is below `watermark - N` |
| `--fail-on-anomaly` | exit 2 when there were rejects or anomalies (for schedulers) |

Omit `--snapshot` on the first run to start from an empty table.

Event format (one per line):

```json
{"lsn": 1022, "op": "u", "ts_ms": 1765090001000,
 "key": {"customer_id": 2},
 "before": {"customer_id": 2, "tier": "silver"},
 "after": {"customer_id": 2, "name": "Ben Okafor", "tier": "gold", "city": "Lagos"}}
```

`op` is `c`, `u`, `d` or `r` (snapshot read, treated as an upsert). `before` may be
partial or null; `after` must be null for deletes and present otherwise.

## Design decisions

- **Order by LSN, not timestamp.** `ts_ms` from different source threads or hosts is
  not a reliable total order; the log sequence number is. `ts_ms` is parsed and kept
  but never used for ordering.
- **Per-row LSN instead of one global watermark.** Skipping everything below a single
  batch watermark would drop legitimate late events for *other* keys. Comparing each
  event with its own key's last LSN keeps those and still makes replays no-ops.
- **Tombstones live in the state file.** Without them, a late update after a delete
  would recreate the row. Compaction is explicit and bounded by a retention window so
  the file does not grow forever.
- **Report, don't guess silently.** Anomalies are always listed with line numbers. The
  `lenient`/`strict` switch only decides whether they are applied, so a pipeline can
  start lenient and tighten later.
- **Malformed lines are quarantined, not fatal.** One bad line should not block a batch
  of good ones; `--fail-on-anomaly` lets the scheduler decide whether to page someone.
- **Keys are compared as strings.** CSV state has no types and JSON events do, so `7`
  and `"7"` are treated as the same key on purpose. Output is sorted naturally
  (2 before 10).
- **Standard library only**, so it can run in a minimal container or a CI job.

## Limitations

- Everything is in memory; the state file must fit in RAM. It has only been run on the
  small sample data here, so there are no performance numbers.
- CSV state loses types: every value comes back as a string, and empty strings and
  nulls are indistinguishable.
- LSNs must be integers that are comparable across the whole stream. Multi-partition
  sources whose offsets are only ordered per partition need a combined ordering key
  first, which this tool does not build.
- No schema evolution handling beyond adding new columns; dropped or renamed columns
  stay in the state file with their old values.
- After a tombstone is compacted, an event older than the delete that arrives later
  can resurrect the row. Choose `--tombstone-retention` larger than your worst
  delivery delay.
- Transactions are not respected: events of one source transaction are applied one by
  one, so a reader of an intermediate state file could see a partial transaction if a
  batch were cut in the middle of one.
- Writes are not atomic. A crash while writing can leave a partial `state.csv`; write
  to a new `--out` directory per run and switch over afterwards.
