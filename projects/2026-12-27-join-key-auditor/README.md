# joinaudit — profile join keys and predict a join's row count before running it

## Problem

Most silent data bugs in a warehouse start at a join. A dimension table that
was supposed to have one row per customer gets a second row for one customer,
and every fact row for that customer is now counted twice. An upstream system
starts zero-padding IDs, and a few percent of orders quietly drop out of an
inner join. Nothing errors; the totals are just wrong.

`joinaudit` reads the two sides of an equi-join (CSV files), counts the keys on
each side, and reports *before* the join runs:

1. The observed relationship over matched keys (1:1, 1:N, N:1, M:N).
2. The exact row counts an inner, left, right and full outer join would emit.
3. Match rates, null-key rows, orphan keys and the keys that dominate the output.
4. Orphan keys that would match after a normalization step (whitespace, case,
   leading zeros, `42.0` vs `42`), with the rule that explains each one.
5. Whether the join meets expectations you set (cardinality, fan-out, match
   rate, null keys, skew), as a CI exit code.

## Architecture

```
joinaudit/
  keys.py      CSV reader and key counter; composite keys; a key with any null
               part is a null key and never matches (SQL semantics)
  analyze.py   matched / left-only / right-only keys, cardinality class,
               predicted inner/left/right/full rows, fan-out, hot keys, skew
  nearmiss.py  normalization rules and orphan-to-key pairing
  expect.py    Expectations and the checks that turn an analysis into violations
  report.py    JSON report and text rendering
  cli.py       python -m joinaudit check
data/
  orders.csv, customers.csv   written by generate.py (seeded); the planted
                              problems are listed in its docstring
```

Row counts come from the full key counts, not a sample. For a key `k` with
`l(k)` left rows and `r(k)` right rows:

| Quantity | Formula |
|---|---|
| inner rows | sum over matched k of `l(k) * r(k)` |
| left join rows | inner + left rows whose key is null or unmatched |
| right join rows | inner + right rows whose key is null or unmatched |
| full join rows | inner + both unmatched counts |
| fan-out | left join rows / left rows (1.0 = no row explosion) |
| top key share | biggest single key's `l*r` / inner rows |
| cardinality | `N` on a side if any *matched* key repeats on that side |

The tests check these formulas against a brute-force nested-loop join.

## Setup

```bash
cd projects/2026-12-27-join-key-auditor
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 23 passed
python data/generate.py                     # optional: rewrites data/*.csv identically
```

## Usage

Orders should be N:1 against the customer dimension, a left join should not
add rows, and at least 95% of orders should find their customer:

```bash
python -m joinaudit check data/orders.csv data/customers.csv --on customer_id \
    --expect N:1 --max-fanout 1.0 --min-left-match 0.95 \
    --max-null-keys 0.05 --max-top-key-share 0.2
```

```
joinaudit: orders [customer_id] x customers [customer_id]
cardinality M:N; matched keys 37, left-only 4, right-only 3

side      rows  null key  distinct  dup keys  max/key
left       200         6        41        41       34
right       41         0        40         1        2

predicted rows: inner 184, left 202, right 187, full 205
match rate: left 91.0%, right 92.7%; fan-out 1.010
hot keys (inner-join rows):
  '5'                      34 x 1 = 34
  '22'                     7 x 1 = 7
  '1'                      6 x 1 = 6
  '13'                     6 x 1 = 6
  '14'                     6 x 1 = 6
near misses (orphans that match after normalization):
  leading_zeros   '0023' ~ '23'  (4 left, 1 right rows)
  whitespace      ' 12' ~ '12'  (3 left, 1 right rows)
  numeric_format  '31.0' ~ '31'  (2 left, 1 right rows)

FAIL: 3 expectation(s) violated
  [cardinality] expected at most N:1, observed M:N; customers keys repeated: 17 x2
  [fanout] left join would emit 202 rows from 200 (fan-out 1.010 > 1)
  [left_match] 91.0% of left rows match, below 95.0%
```

Reading it: the duplicate customer 17 turns the join M:N and adds 2 rows to a
left join. The 18 unmatched orders are 6 with a blank key, 3 for a customer
that does not exist (`999`) and 9 whose keys were formatted differently; the
near-miss list shows the last group is fixable by normalizing keys. The exit
code is 1, so a pipeline step can stop here.

Other options: `--left-on` / `--right-on` when the key columns have different
names, comma-separated columns for composite keys (`--on order_date,store_id`),
`--top N` hot keys, and `--json` for the machine-readable report. Exit codes:
0 all expectations met, 1 an expectation failed, 2 bad input (missing file or
key column).

## Design decisions

- **Exact counts instead of sampling.** Keys are counted in one pass with a
  `Counter`; the predicted row counts are then exact, which is what you want
  when the question is "did a duplicate slip in". The cost is memory
  proportional to distinct keys.
- **Cardinality over matched keys only.** Duplicates among orphan keys never
  reach the output, so they do not make a join 1:N. The side tables still
  report every duplicated key.
- **Cardinality expectations are upper bounds.** `--expect N:1` passes for an
  observed 1:1, because a unique fact key is not a problem; it fails for 1:N
  or M:N and names the repeated keys on the side that was supposed to be unique.
- **Near misses are ordered rules, each including the previous.** An orphan is
  attributed to the first rule that makes it match, so the report says the
  least invasive fix. A left orphan is compared with *all* right keys: `'0023'`
  rows are lost even though a clean `'23'` exists and matches.
- **Raw values, no implicit normalization.** The join is audited as the
  database would run it on strings; normalization only appears as a suggestion.

## Limitations

- Equality joins only; range, inequality and `IS NOT DISTINCT FROM` joins
  (where null matches null) are not modeled.
- Keys are compared as strings exactly as they appear in the CSV. A database
  that compares typed columns (e.g. integer `23` = `0023` cast) may match rows
  this tool counts as orphans; the near-miss list is where those show up.
- Everything is held in memory; there is no streaming or approximate mode for
  key sets larger than RAM, and it reads CSV only.
- Near-miss rules are a fixed list of four. Other mismatches (Unicode
  look-alikes, date formats, swapped composite-key order) are not detected.
- One CSV pair per run; it does not follow a chain of joins or read a SQL query.
- Only tested on the small synthetic data in `data/` and the unit-test cases;
  no performance numbers have been measured.
