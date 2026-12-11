# schemaevo — JSON Lines schema inference and evolution compatibility checks

## Problem

Event streams and data-lake landing zones are often written as JSON Lines with no
declared schema. Producers add fields, drop fields, start sending `null`, or switch a
column from integers to decimals, and downstream jobs find out when they break.
`schemaevo` infers a field-level schema from sample JSONL files and compares two
versions (old vs new) to say which changes are safe for which side to deploy first,
using the backward / forward / full vocabulary of schema registries. It is small,
dependency-free and intended as a CI gate on sample files or saved schemas.

## Architecture

```
schemaevo/
  infer.py    walk records -> per-path stats (present, nulls, types) -> schema dict
  jsonl.py    JSONL reader with line-numbered rejects; schema save/load; .jsonl-or-.json loader
  compat.py   rule table (RULES), compare(old, new) -> [Change], breaking(changes, mode)
  cli.py      `python -m schemaevo infer|check`, text or JSON report, exit codes
data/
  orders_v1.jsonl   6 orders: integer amounts, customer.email, optional note
  orders_v2.jsonl   6 lines (2 bad): decimal amounts, customer.tier, channel,
                    nullable status, optional items[].discount, no email/note
```

**Paths.** Nested keys are joined with `.`, array elements get `[]`:
`items`, `items[]`, `items[].sku`.

**Required vs nullable** are tracked separately. A field is *required* when it is
present in every occurrence of its enclosing object (so `customer.tier` can be
required even if `customer` is optional), and *nullable* when any value was `null`.
Integer and number together widen to `number`; other mixes are kept as a union.

**Compatibility rules** (`compat.RULES`):

| Change | Backward (new reads old) | Forward (old reads new) |
|--------|:---:|:---:|
| added optional field | yes | yes |
| added required field | no | yes |
| removed optional field | yes | yes |
| removed required field | yes | no |
| type widened (e.g. integer -> number) | yes | no |
| type narrowed | no | yes |
| type changed (disjoint) | no | no |
| became nullable | yes | no |
| became non-nullable | no | yes |
| became optional | yes | no |
| became required | no | yes |

`full` needs both. Children of an added or removed field are not reported again.

## Setup

```bash
cd projects/2026-12-11-jsonl-schema-evolution
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q               # 37 passed
```

Requires Python 3.10+.

## Usage

Infer and print or save a schema:

```bash
python -m schemaevo infer data/orders_v1.jsonl
python -m schemaevo infer data/orders_v2.jsonl -o v2.schema.json
```

Compare two versions; each side may be a `.jsonl` data file or a saved `.json` schema:

```bash
python -m schemaevo check --old data/orders_v1.jsonl --new data/orders_v2.jsonl --mode backward
```

Output on the sample data (rejects go to stderr):

```
reject data/orders_v2.jsonl:4: invalid JSON: Expecting ',' delimiter
reject data/orders_v2.jsonl:5: line is not a JSON object
ok       amount: type_widened (integer -> number) [backward=yes forward=no]
BREAKING channel: added_required (old data lacks this field, new readers expect it) [backward=no forward=yes]
ok       customer.email: removed_required (old readers expect this field, new data omits it) [backward=yes forward=no]
BREAKING customer.tier: added_required (old data lacks this field, new readers expect it) [backward=no forward=yes]
ok       items[].discount: added_optional (new optional field) [backward=yes forward=yes]
ok       note: removed_optional (optional field dropped) [backward=yes forward=yes]
ok       status: became_nullable (old readers may receive null) [backward=yes forward=no]
mode=backward: INCOMPATIBLE (2 breaking)
```

`--mode forward` reports 3 breaking changes, `--mode full` 5. Add `--json` for a
machine-readable report. Exit code is 0 when compatible, 1 when not, 2 on bad input.

## Design decisions

- **Inferred, not declared.** The tool learns schemas from data so it works where no
  schema exists yet; saved schemas let CI compare against a reviewed baseline
  instead of re-sampling old data.
- **Explicit rule table.** Every verdict comes from one row of `RULES`, which keeps
  the behaviour auditable and is tested row by row.
- **Required relative to parent.** Judging presence against the enclosing object
  avoids marking every child of an optional object as optional.
- **Rejects, not crashes.** Bad lines are reported with file and line number and the
  rest of the file is still used, matching how landing-zone data usually looks.
- **Stdlib only** so it can run in any CI image.

## Limitations

- Inference only sees the sample it is given: a field that is optional in reality
  but present in every sampled record is reported as required, and rare types can be
  missed. Results are as good as the sample.
- Keys that contain `.` or end with `[]` are ambiguous in the path notation.
- No value-level constraints (enums, ranges, formats, string lengths); only types,
  presence and nullability.
- Arrays are treated as homogeneous lists; tuple-like arrays with positional types
  are merged into one element type.
- Field renames show up as one removal plus one addition; there is no rename detection.
- The whole file is streamed but all distinct paths are kept in memory; very wide,
  highly dynamic keys (e.g. maps keyed by IDs) produce one path per key.
- Not tested against large files or benchmarked; no performance claims are made.
