# contractcheck — CSV data contract checker (stdlib only)

## Problem
Upstream teams change file exports without warning: a column is renamed, a status gets a new value, amounts arrive as text. A data contract writes down what a file must look like so a pipeline can reject a bad drop *before* loading it. `contractcheck` validates a CSV against a small JSON contract and returns a machine-readable report plus an exit code a scheduler can act on.

## Architecture
```
contract.json ─► load_contract() ─► Contract (validated rules, typed bounds)
                                        │
data.csv ─► csv.reader ─► check_rows():  header checks (missing / unexpected / duplicate)
                                        per-row: width → null → type → allowed/min/max/pattern/length/unique
                                        primary key: null + duplicate
                                        row count bounds
                                        │
                                   Report ─► JSON (counts + first 5 examples per rule, with line numbers)
```
- `contractcheck/core.py` – contract parsing, value parsing, checks, `Report`.
- `contractcheck/cli.py` – CLI and exit codes (0 pass, 1 violations, 2 bad contract or unreadable input).
- `data/orders.contract.json`, `data/orders.csv` – sample contract and a file with planted problems.
- `data/expected_report.json` – the report for the sample (checked by a test).

## Setup
```
pip install -r requirements.txt   # pytest only; runtime is the standard library (Python 3.11+)
```

## Usage
```
python -m contractcheck data/orders.contract.json data/orders.csv --out report.json
```
Column rules: `type` (`string`, `integer`, `decimal`, `boolean`, `date`, `datetime`), `nullable`, `allowed`, `min`, `max`, `pattern`, `min_length`, `max_length`, `unique`. Table rules: `primary_key` (one or more columns), `allow_extra_columns`, `row_count.min` / `row_count.max`.

The sample plants ten problems and the report finds each one: a bad email, an unknown status (`refunded`), a missing customer id, a negative amount, a duplicate `order_id`, an invalid boolean (`maybe`), a non-numeric amount, a date before the contract's minimum, an amount above the maximum, and an impossible date (`2026-13-01`).

Tests: `python -m pytest -q` (22 tests).

## Design decisions
- **Contract is validated up front.** Unknown keys (e.g. a typo like `nullabel`), unknown types, bad regexes and `min` on a string column fail with exit code 2 instead of silently passing data.
- **Typed comparisons.** Values are parsed to `int`/`Decimal`/`date` before `min`, `max` and `allowed`, so `9 < 10` numerically and `01` matches allowed `1`. `Decimal` avoids float rounding at bounds like `10000.01`.
- **A failed type check stops the other checks for that cell**, so one bad value produces one violation rather than a cascade.
- **Exact counts, capped examples.** Each rule keeps a full count but only the first five examples with line numbers, so reports stay small on large files.
- **Streaming.** Rows are read once with `csv.reader`; only `unique` and primary-key sets are held in memory.

## Limitations
- CSV with a header row and UTF-8 only; no type inference or contract generation.
- Whitespace-only cells count as null. There is no way to require a literal empty string.
- `unique` and primary-key checks keep every key in memory, so very large files with these rules need enough RAM.
- `pattern` uses Python `re.search`; anchor with `^...$` for full matches.
- No cross-column or cross-file rules (e.g. `ship_date >= order_date`, foreign keys).
