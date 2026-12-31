# compactplan — plan small-file compaction for partitioned tables

## Problem

Streaming jobs, frequent micro-batches and over-partitioned writes leave
tables made of thousands of tiny files. Every file costs a metadata lookup,
an open and a footer read, so query planning and scans slow down long before
the data volume does. The fix is compaction: rewrite many small files in a
partition into a few files near a target size. Doing it well means deciding
*which* files to rewrite, not rewriting everything every night:

- Files already near the target should be left alone; rewriting them is pure
  write amplification.
- A partition that is still being written should be skipped, or the
  compaction races the writer.
- When the rewrite budget for a run is limited, the jobs that remove the most
  files per byte rewritten should go first.
- A plan made at 00:30 may be wrong by the time it runs. If an input file was
  deleted or rewritten in between, running the job would fail or drop data.

`compactplan` reads a file manifest (CSV: `path,partition,size_bytes,modified_at`),
produces a deterministic compaction plan with exact input lists, projects the
before/after file counts, and re-checks a saved plan against a newer manifest
before it is executed. It does not read or write data files itself.

## Architecture

```
compactplan/
  manifest.py   CSV loader; duplicate paths, bad sizes and bad timestamps are
                errors with line numbers; naive timestamps are UTC
  planner.py    PlanConfig, first-fit decreasing bin packing, hot-partition
                cooldown, ranked rewrite budget -> Plan (jobs + per-partition status)
  report.py     before/after totals, JSON plan document, text table
  staleness.py  compare a saved plan's inputs with a newer manifest
  cli.py        python -m compactplan plan | check
data/
  manifest.csv, manifest_later.csv   written by generate.py (seeded); the
                                     planted cases are listed in its docstring
```

Per partition:

1. A file is *small* if it is under `small_fraction × target` (default 0.75 × 128 MiB = 96 MiB).
2. Small files are packed first-fit decreasing into bins of at most `target` bytes;
   each bin becomes one output file.
3. Bins with fewer than `min_input_files` (default 2) inputs are dropped.
4. A partition whose newest file is younger than the cooldown (default 60 min) is *hot* and gets no jobs.

Then all jobs are ranked by files removed per MiB rewritten and taken
greedily while they fit the rewrite budget. Each partition ends up
`planned`, `partial`, `budget` (all deferred), `hot` or `healthy`.

## Setup

```bash
cd projects/2026-12-31-small-file-compaction-planner
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 29 passed
python data/generate.py                     # optional: rewrites data/*.csv identically
```

## Usage

Plan the sample table as of 00:30 UTC with the defaults:

```bash
python -m compactplan plan data/manifest.csv --as-of 2026-12-31T00:30:00Z
```

```
compactplan: as of 2026-12-31T00:30:00+00:00, target 128.0 MiB, small < 96.0 MiB

partition         files  after  small  status
dt=2026-12-24         5      5      1  healthy (1 small file(s), no bin with 2+ inputs)
dt=2026-12-25        60      2     60  planned
dt=2026-12-26        15      6     12  planned
dt=2026-12-27       200      1    200  planned
dt=2026-12-28        30      5     30  planned
dt=2026-12-29        26      2     26  planned
dt=2026-12-30        40     40     40  hot (last write 20 min ago, inside cooldown)

files 376 -> 61; small-file ratio 98.1% -> 73.8%
rewrite 1328.9 MiB in 13 job(s) (write amplification 57.5%); 0 deferred
jobs:
  dt=2026-12-25#0     25 files -> 1 (127.2 MiB)
  dt=2026-12-25#1     35 files -> 1 (75.7 MiB)
  dt=2026-12-26#0      4 files -> 1 (125.4 MiB)
  dt=2026-12-26#1      5 files -> 1 (124.2 MiB)
  dt=2026-12-26#2      3 files -> 1 (35.3 MiB)
  dt=2026-12-27#0    200 files -> 1 (109.4 MiB)
  dt=2026-12-28#0      5 files -> 1 (127.5 MiB)
  dt=2026-12-28#1      5 files -> 1 (126.2 MiB)
  dt=2026-12-28#2      7 files -> 1 (127.5 MiB)
  dt=2026-12-28#3      8 files -> 1 (127.8 MiB)
  dt=2026-12-28#4      5 files -> 1 (60.8 MiB)
  dt=2026-12-29#0     18 files -> 1 (127.9 MiB)
  dt=2026-12-29#1      8 files -> 1 (33.9 MiB)
```

Reading it: the 200 tiny files in `dt=2026-12-27` become one file. The lone
20 MiB file in `dt=2026-12-24` is left alone because there is nothing to
merge it with, and `dt=2026-12-30` is skipped because it was written 20
minutes ago. The small-file ratio after the plan is still high because the
hot partition's 40 files are untouched and some outputs (the last bin of a
partition) are themselves under 96 MiB; the ratio counts files, not bytes.

With a 300 MiB rewrite budget, and the JSON plan saved for later:

```bash
python -m compactplan plan data/manifest.csv --as-of 2026-12-31T00:30:00Z \
    --max-rewrite-mib 300 --out plan.json
```

```
files 376 -> 132; small-file ratio 98.1% -> 93.9%
rewrite 279.8 MiB in 4 job(s) (write amplification 12.1%); 9 deferred
jobs:
  dt=2026-12-25#1     35 files -> 1 (75.7 MiB)
  dt=2026-12-27#0    200 files -> 1 (109.4 MiB)
  dt=2026-12-28#4      5 files -> 1 (60.8 MiB)
  dt=2026-12-29#1      8 files -> 1 (33.9 MiB)
```

The budget goes to the jobs with the best files-per-MiB ratio (200 files for
109 MiB first), not to the fullest bins.

Before running the jobs, re-check the plan against the current manifest.
In `manifest_later.csv` one input was deleted and other files were written:

```bash
python -m compactplan check plan.json data/manifest_later.csv
```

```
compactplan check: 4 job(s), 1 stale
  dt=2026-12-25#1    ok
      note: 1 file(s) written to partition since plan, outside this job
  dt=2026-12-27#0    STALE
      missing  events/dt=2026-12-27/part-00007.parquet
  dt=2026-12-28#4    ok
      note: 1 file(s) written to partition since plan, outside this job
  dt=2026-12-29#1    ok
```

Exit code 1: `dt=2026-12-27#0` must be re-planned. The rewritten
`dt=2026-12-25/part-00003` belonged to a job the budget deferred, so it shows
only as a note.

Other options: `--target-mib`, `--small-fraction`, `--min-input-files`,
`--cooldown-minutes`, `--json` (print the plan or check result as JSON), and
`--max-small-ratio-after R` (exit 1 if the projected small-file ratio is
above R). Exit codes: 0 ok, 1 gate failed or stale jobs, 2 bad input.

## Design decisions

- **Plan, don't execute.** The output is a list of jobs with exact input
  paths, sizes and times. The engine that rewrites files (Spark, DuckDB, an
  Iceberg/Delta procedure) stays in charge of the actual rewrite and commit.
- **First-fit decreasing.** It is simple, deterministic (ties broken by path)
  and leaves no two bins that could be merged; the tests check that property
  and capacity on random inputs. It is not an optimal packing.
- **Leave near-target files alone.** Only files under the small threshold are
  candidates, so a partition of 120 MiB files is never rewritten to gain a few
  MiB per file.
- **Rank by files removed per MiB.** The cost of a job is the bytes it
  rewrites and the benefit is files removed, so the budget goes to the
  cheapest file-count reduction first. Partial bins of tiny files rank high.
- **Cooldown by newest file.** A partition with a recent write is treated as
  open. This is a heuristic for "the writer is done"; it says nothing about
  late writers that arrive after the cooldown.
- **Staleness by size and mtime.** Both are in every manifest and cheap to
  compare; a mismatch on either makes the job stale rather than guessing.

## Limitations

- Output sizes are estimated as the sum of input sizes. Real rewrites
  recompress and re-encode, so actual output files can be noticeably smaller
  or larger than planned, and a bin planned at 127 MiB can exceed the target.
- Only file sizes are considered: no row counts, sort order, clustering,
  delete files or schema differences between files. Files with different
  schemas in one partition would be packed together.
- Staleness compares size and modification time, not content hashes. A file
  rewritten in place with the same size and timestamp would not be detected.
- The cooldown is a fixed window; there is no knowledge of open transactions
  or table-format snapshots, so it is not a substitute for the engine's own
  conflict detection at commit time.
- The budget is greedy by ratio, which is not guaranteed to be the best use
  of the budget (that is a knapsack problem).
- Manifest CSV only; it does not list files from object storage or read
  Iceberg/Delta/Hive metadata. Tested only on the synthetic manifests in
  `data/` and the unit tests; no performance numbers have been measured.
