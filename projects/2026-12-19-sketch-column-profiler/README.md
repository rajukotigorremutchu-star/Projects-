# sketchprof — mergeable sketch-based column profiler for CSV partitions

## Problem

Profiling a column (how many distinct values, which values dominate, what the
median and p99 are) is easy on one file and awkward on a partitioned table:
exact distinct counts and quantiles cannot be added up across partitions, so
every new day of data means re-reading all of history, or keeping every value
in memory.

`sketchprof` profiles each partition into small sketches that **merge**: the
profile of Monday plus the profile of Tuesday equals the profile of both days,
without touching the raw rows again. It also ships a `compare` command that
measures the sketch error against exact statistics on your own data, so the
approximation is something you check rather than trust.

## Architecture

```
sketchprof/
  hashing.py   stable blake2b hashes (Python's hash() is salted per process,
               which would make saved sketches unmergeable across runs)
  sketches.py  HyperLogLog   distinct counts, 2**p one-byte registers,
                             linear counting for small cardinalities
               CountMinTopK  Count-Min table (independent hash per row) plus a
                             bounded candidate list of heavy hitters
               KLL           quantile sketch with seeded random compaction
               all three: add, merge, to_dict/from_dict
  profile.py   ColumnProfile (rows, nulls, type inference, the three sketches)
               TableProfile  (CSV reader, partition merge incl. columns that
               exist in only some partitions, JSON state, report)
  accuracy.py  exact statistics in memory and per-column error vs. the sketches
  cli.py       python -m sketchprof profile | merge | compare
data/
  generate.py              seeded generator for the sample
  orders_2026-12-17.csv    1500 orders
  orders_2026-12-18.csv    1500 orders (skewed countries, repeat customers,
                           log-normal amounts, 92% null coupons, a few 'n/a')
```

What each sketch answers and how its error behaves (defaults in brackets):

| Question | Sketch | Error |
|---|---|---|
| distinct values | HyperLogLog [p=12, 4 KiB] | relative standard error 1.04/√2^p ≈ 1.6% |
| most frequent values | Count-Min [2048 × 4] + 64 candidates | never undercounts; overcount ≤ e/2048 · N with probability ≥ 1 − e^-4 |
| median, p90, p99, min, max | KLL [k=200, ~500 floats] | rank error about 1.7/k ≈ 0.9% (typical, not a hard bound); min and max exact |

## Setup

```bash
cd projects/2026-12-19-sketch-column-profiler
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 29 passed
```

## Usage

Profile partitions (each file is profiled on its own and then merged, the way
separate jobs would):

```bash
python -m sketchprof profile data/orders_*.csv
```

```
3000 rows from 2 partition(s)

order_id (string): nulls 0 (0.0%), ~3000 distinct [2902, 3000]
  near-unique: top values omitted

customer_id (string): nulls 0 (0.0%), ~260 distinct [252, 269]
  top: C0010=305, C0011=245, C0012=222, C0013=178, C0014=156

amount (mixed): nulls 6 (0.2%), ~2353 distinct [2277, 2430]
  top: 14.49=6, 13.10=5, 30.74=5, 44.23=5, n/a=5
  min=1.41 p50=24.36 p90=67.42 p99=154.49 max=388.94

coupon (string): nulls 2756 (91.9%), ~3 distinct [3, 3]
  top: VIP20=99, WELCOME10=83, FREESHIP=62
...
```

`amount` comes out as `mixed` because of the `n/a` and `-` cells, which is the
kind of thing a profile is for. The bracket after the distinct count is ±2
standard errors, capped at the non-null row count.

Save state per partition and merge later without the data:

```bash
python -m sketchprof profile data/orders_2026-12-17.csv --state-out d17.json
python -m sketchprof profile data/orders_2026-12-18.csv --state-out d18.json
python -m sketchprof merge d17.json d18.json --json
```

Check the approximation against exact statistics, optionally as a CI gate
(exit 1 when a threshold is exceeded, 2 on bad input):

```bash
python -m sketchprof compare data/orders_*.csv --max-distinct-error 0.05 --max-rank-error 0.02
```

```
column          distinct  estimate  rel err  top recall  rank err
order_id            3000      3000    0.00%        100%         -
customer_id          258       260    0.81%        100%         -
amount              2358      2353    0.21%         40%     0.36%
items                 12        12    0.15%        100%     0.13%
...
```

Other options: `--top`, `--quantiles 0.25,0.5,0.75`, `--delimiter`, and the
sketch sizes `--hll-p`, `--cms-width`, `--cms-depth`, `--kll-k`, `--seed`.

## Design decisions

- **Merge is the core feature.** HyperLogLog merges by register-wise max and
  Count-Min by cell-wise sum, so a merged profile is bit-for-bit the profile of
  one pass over all rows (a test checks this). KLL merges by concatenating
  levels and re-compacting; the result is not identical to one pass but stays
  within the same error (also tested).
- **Independent row hashes in Count-Min.** The first version used double
  hashing (`h1 + i·h2`). A test caught a value with 141 occurrences estimated
  at 11,562: with double hashing two values collide in *every* row with
  probability 1/width², not 1/width^depth. Each row now gets its own 32-bit
  slice of one blake2b digest.
- **Near-unique columns hide their top values.** On `order_id` the "heaviest"
  values had counts of 3 to 4, all hash collisions. When the distinct estimate
  reaches 95% of non-null rows the report says `near_unique` instead.
- **Top values carry a lower bound.** `count_upper` is the Count-Min estimate;
  `count_lower` subtracts the overcount bound, so a reader can see when a
  "top value" might be noise.
- **Deterministic.** Hashes are seeded blake2b and KLL compaction uses a
  seeded RNG, so the same input in the same order gives the same output.
- **Columns missing from a partition count as nulls** for that partition's
  rows, so schema drift between partitions does not break a merge.

## Limitations

- Measured accuracy above is on 3000 sample rows only; the error figures in
  the table are the textbook bounds, not something this project benchmarked at
  scale. Use `compare` on a sample of your own data.
- Heavy hitters are only meaningful when their counts are well above the
  Count-Min overcount bound. On `amount`, where the most common value occurs 6
  times and the bound is about 4, the top-5 recall is 40%.
- The candidate list can miss a value that was evicted early and became
  frequent later (for example, sorted input). Count estimates stay correct;
  only membership in the list is affected.
- The saved state is large relative to the sample: about 240 KB of JSON for
  7 columns, dominated by the 2048 × 4 Count-Min table per column. A binary
  format or smaller width would shrink it.
- Values are compared as stripped strings: `1`, `1.0` and `01` are three
  distinct values. Numeric parsing is `float()`; dates are profiled as strings.
- Pure Python: profiling the 3000 sample rows takes well under a second here,
  but expect it to be much slower than a columnar engine on large files.
- Only CSV input with a header row; no Parquet, JSON or compressed files.
