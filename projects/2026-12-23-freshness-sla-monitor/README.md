# freshwatch — freshness, completeness and volume SLA monitor with upstream root-cause attribution

## Problem

A pipeline of partitioned tables breaks in chains. One lost hour in an
ingestion table means the daily staging table built from it never lands,
then the fact table on top of that, then the report. A monitor that checks
each table on its own raises four alerts for one problem, and the on-call
engineer has to work out by hand which one is the cause.

`freshwatch` reads a small catalog (each table's cadence, SLA and upstream
tables) and a load log (one row per partition load), and answers three
questions as of a point in time:

1. Which due partitions are missing, empty, late or unusually small/large?
2. Which of those problems are explained by a problem upstream, and which are
   *root* problems that someone has to fix?
3. What does each root problem block downstream?

## Architecture

```
freshwatch/
  catalog.py    TableSpec (hourly/daily cadence, SLA, since, upstream, volume
                settings), partition windows and deadlines, catalog
                validation, topological order with cycle detection
  checks.py     load-log reader (bad rows skipped with line numbers) and
                per-table checks: missing, empty, late, volume (robust z)
  rootcause.py  traces each bad partition to overlapping bad partitions in
                its upstream tables; failing / blocked / warn / ok status,
                root problems and their blast radius
  report.py     JSON report and text rendering
  cli.py        python -m freshwatch check
data/
  catalog.json  7 tables: 2 hourly raw tables, 2 daily reference tables,
                a staging -> fact -> report chain
  loads.csv     397 loads written by generate.py (seeded)
  generate.py   the scenario, described in its docstring
```

Definitions the checks use:

| Term | Meaning |
|---|---|
| partition window | `[start, start + cadence)`; keys are `YYYY-MM-DD` (daily) or `YYYY-MM-DDTHH` (hourly), UTC |
| deadline | window end + `sla_hours` |
| due | deadline <= as-of; every partition from `since` onwards is expected |
| missing (error) | due and no load at or before as-of |
| empty (error) | the latest load of the partition wrote 0 rows |
| late (warn) | the *first* load came after the deadline |
| volume (warn) | newest partition's rows vs. the previous `window` partitions: `0.6745·(x − median)/MAD`, MAD floored at max(1% of median, 1 row), flagged at `|z| >= threshold` once `min_history` partitions exist |
| explained | an error partition of T overlaps in time an error partition of one of T's upstream tables |
| failing / blocked | T has at least one unexplained error / every error of T is explained upstream |

## Setup

```bash
cd projects/2026-12-23-freshness-sla-monitor
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 28 passed
python data/generate.py                     # optional: rewrites data/loads.csv identically
```

## Usage

```bash
python -m freshwatch check --catalog data/catalog.json --loads data/loads.csv \
    --as-of 2026-12-23T09:00Z
```

```
freshwatch as of 2026-12-23T09:00:00Z: 2 failing, 2 blocked, 2 warn, 1 ok

Root problems (fix these first):
  raw_orders 2026-12-22T05  -> blocks stg_orders 2026-12-22, fct_revenue 2026-12-22, rpt_daily_kpis 2026-12-22
  fct_revenue 2026-12-19  -> blocks nothing downstream

table            status   loaded/due      age  latest
fct_revenue      failing     5/7        33.0h  2026-12-21
    error missing 2026-12-19: not loaded; deadline 2026-12-20 06:00Z passed 75h00m ago
    error missing 2026-12-22: not loaded; deadline 2026-12-23 06:00Z passed 3h00m ago  [upstream: stg_orders 2026-12-22]
raw_orders       failing   175/176       1.0h  2026-12-23T07
    error missing 2026-12-22T05: not loaded; deadline 2026-12-22 07:00Z passed 26h00m ago
rpt_daily_kpis   blocked     6/7        33.0h  2026-12-21
    error missing 2026-12-22: not loaded; deadline 2026-12-23 08:00Z passed 1h00m ago  [upstream: fct_revenue 2026-12-22]
stg_orders       blocked     6/7        33.0h  2026-12-21
    error missing 2026-12-22: not loaded; deadline 2026-12-23 03:00Z passed 6h00m ago  [upstream: raw_orders 2026-12-22T05]
dim_customers    warn       14/14        9.0h  2026-12-22
    warn  volume  2026-12-22: 23950 rows vs median 48034 of last 7 (robust z -33.8, threshold 4)
raw_payments     warn      176/176       1.0h  2026-12-23T07
    warn  late    2026-12-21T14: arrived 2h40m after its deadline
fx_rates         ok         14/14        9.0h  2026-12-22
```

Exit code is 1 here because tables are failing or blocked. One lost hour of
`raw_orders` produced three missing downstream partitions, and the report
lists it once, as a root problem, with what it blocks. `fct_revenue` is
*failing* rather than blocked because its 2026-12-19 gap has no upstream
explanation: its own job failed that day.

Other options:

* `--json` prints the full report: summary counts, root problems with their
  impacts, and per-table findings with `caused_by` for each error.
* `--as-of` replays the monitor at an earlier time; loads after that time are
  ignored. Without it, the current UTC time is used.
* `--fail-on warn` also fails on late and volume warnings (default: only
  failing or blocked tables fail). Exit codes: 0 clean, 1 breach, 2 the
  catalog or load log could not be read.

Catalog entry:

```json
{"name": "stg_orders", "cadence": "daily", "sla_hours": 3, "since": "2026-12-16",
 "upstream": ["raw_orders"],
 "volume": {"window": 7, "min_history": 4, "threshold": 4.0}}
```

The load log needs the columns `table,partition,loaded_at,row_count`.
`loaded_at` is ISO-8601; values without an offset are read as UTC.

## Design decisions

* **Attribution by overlapping windows, not by table.** A downstream gap only
  counts as explained if an upstream gap overlaps the same time window. A
  table whose upstream is broken on Monday but which itself is missing
  Thursday is still a root problem. This is what keeps `fct_revenue
  2026-12-19` from being blamed on `raw_orders`.
* **Mixed tables are failing.** If some of a table's errors are explained and
  some are not, it is reported as failing, because there is something to fix
  in that table.
* **Lateness by first load, row counts by last load.** A backfill run days
  later should replace the row count but must not turn an on-time partition
  into a late one (`stg_orders 2026-12-20` in the sample was reloaded).
* **Robust z-score with a floor.** Median and MAD are not moved by one bad
  day in the history the way a mean and standard deviation are. The floor
  stops a perfectly flat history (MAD 0) from flagging a 1-row change.
* **Only the newest partition is volume-checked.** It is a monitor for "is
  today's data right"; re-scoring old partitions on every run would repeat
  old warnings. Missing and late checks do cover the whole history from `since`.
* **Bad load-log rows are skipped and listed, not fatal.** One malformed row
  should not hide every other table's status; the report shows the line
  numbers. A bad catalog, in contrast, stops the run (exit 2).

## Limitations

* Only hourly and daily cadences, in UTC. No weekly/monthly partitions, no
  business-day calendars and no time zone-local partition keys.
* Dependencies are table-level. If a daily table only reads part of an
  hourly table's day, a gap in the unread part is still treated as an
  explanation. Partition mappings other than "overlapping time window"
  (for example a table that reads yesterday's upstream) are not modelled.
* Attribution only covers errors (missing, empty). Volume and late warnings
  are not traced upstream, so an upstream volume drop that causes a
  downstream volume drop shows as two separate warnings.
* The volume check uses a fixed threshold per table and no seasonality: an
  hourly table with a strong day/night pattern needs a wide window or a high
  threshold, or it will raise false warnings. In the sample, `raw_orders`
  uses a 24-partition window because a 7-partition window flagged ordinary
  noise during development.
* The load log is assumed to record successful loads only and to be
  complete. A load that succeeded but was not logged shows up as missing.
* Everything is in memory and recomputed from the full log on every run;
  this is fine for thousands of loads, not for years of minute-level history.
* The sample data is synthetic and the scenario is designed; the
  checks have not been tuned on a real pipeline's history.
