# jsonpatchkit — RFC 6901 JSON Pointer and RFC 6902 JSON Patch: atomic apply, LCS-based diff and guarded patches (stdlib only)

## Problem

JSON Patch is how many APIs (Kubernetes, HTTP `PATCH` with
`application/json-patch+json`, config stores) express "change this document".
It looks simple, but the details are where implementations disagree or break:

* pointer escaping: `~1` is `/` and `~0` is `~`, and decoding them in the
  wrong order turns `~01` into `/` instead of `~1`;
* array indexes: `01` is not a valid index, `-` means "after the last
  element" and is only meaningful for `add`;
* `test` compares JSON values, but in Python `True == 1`, so a naive
  implementation passes `{"op": "test", "value": 1}` against `true`;
* a patch is all-or-nothing, so a failure at op 7 must not leave ops 1 to 6
  applied to the caller's document;
* a patch computed from v1 to v2 and applied to a document someone else
  changed in the meantime silently overwrites their change.

`jsonpatchkit` implements pointer resolution, patch apply and patch
generation with those cases handled explicitly, plus a "guarded" diff mode
that turns a patch into an optimistic-concurrency check.

## Architecture

```
jsonpatchkit/
  errors.py   PointerError, PatchError (carries the failing op's index),
              TestFailed (a test op compared unequal: a conflict, not bad input)
  pointer.py  parse / format_pointer / resolve / resolve_parent / exists;
              strict array index rules and "-" for insert positions
  patch.py    validate() checks every op's shape before anything runs;
              apply_patch() works on a deep copy and returns it only if all
              ops succeed; json_equal() compares with JSON types
              (true != 1, 1 == 1.0, object key order ignored)
  diff.py     diff(source, target, guard=False): objects key by key in sorted
              order; arrays aligned with an LCS edit script, with a deleted
              element facing an inserted one diffed in place; guard=True adds
              a test op before every remove and replace; summarize()
  cli.py      diff / apply / check / get
data/
  service_v1.json         deploy config for an orders service
  service_v2.json         the next release: replicas, image, env, a new route
  service_v1_edited.json  v1 with replicas changed by another writer
  rollout_patch.json      hand-written patch using all six ops and escaped keys
  bad_patch.json          second op uses the invalid array index "07"
```

## Setup

```bash
cd projects/2026-12-30-json-patch-toolkit
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 80 passed
```

## Usage

```bash
# Patch from v1 to v2 (8 ops: 3 add, 1 remove, 4 replace)
python -m jsonpatchkit diff --stats data/service_v1.json data/service_v2.json

# Guarded patch: 13 ops, a test before each of the 5 removes/replaces
python -m jsonpatchkit diff --guard data/service_v1.json data/service_v2.json -o /tmp/guarded.json
python -m jsonpatchkit check data/service_v1.json /tmp/guarded.json
# ok: 13 ops (3 add, 1 remove, 4 replace, 5 test) apply cleanly

# The same patch against a copy someone else edited
python -m jsonpatchkit check data/service_v1_edited.json /tmp/guarded.json
# conflict: op #9 (test): value at '/replicas' is 4, expected 3     (exit 1)

python -m jsonpatchkit apply data/service_v1.json data/rollout_patch.json
python -m jsonpatchkit check data/service_v1.json data/bad_patch.json
# error: op #1 (remove): array index '07' is not a non-negative integer without leading zeros   (exit 2)

python -m jsonpatchkit get data/service_v1.json '/annotations/team~1owner'
```

Exit codes: 0 success, 1 a `test` op failed (or `diff --exit-code` found
differences), 2 bad input (unreadable JSON, malformed patch, path that does
not resolve). Global options such as `--indent` go before the subcommand.

## Design decisions

* **Copy, then apply.** `apply_patch` deep-copies the input and mutates the
  copy. That costs memory proportional to the document but makes atomicity
  trivial and keeps the caller's object unchanged on failure. Values taken
  from the patch (`add`, `replace`, `copy`) are copied too, so later edits to
  the result never alias the patch or another part of the document.
* **Validate first.** The whole patch is shape-checked (known op, required
  members, well-formed pointers) before the first op runs, so a typo in the
  last op is reported without doing any work.
* **Conflicts are not errors.** `TestFailed` is a subclass of `PatchError` but
  the CLI gives it its own exit code, so a script can retry on a conflict and
  stop on a broken patch.
* **LCS for arrays.** Index-by-index comparison turns "insert one element at
  the front" into a replace of every element. The LCS alignment gives a single
  `add`. Unmatched deletes and inserts in the same gap are paired and diffed
  recursively, so a changed field inside an array of objects becomes one
  `replace` of that field.
* **Deterministic output.** Object keys are processed in sorted order, so the
  same inputs always give the same patch, which matters for code review and
  for snapshot tests.
* **Guard ops come from the source document.** `guard=True` records the value
  that is about to be removed or replaced. It does not guard `add` targets, and
  RFC 6902 has no "must not exist" test, so a concurrent writer who adds the
  same key is not detected.

## Limitations

* The diff never emits `move` or `copy`. A renamed key or a reordered array
  becomes remove plus add, which is correct but larger than necessary.
* Array alignment is O(n·m) time and memory per array. Fine for config
  files and API payloads with hundreds of elements; not for arrays with tens
  of thousands of elements.
* The diff is minimal in the LCS sense for each array, not globally minimal
  in patch size, and it is not tuned for any particular downstream consumer.
* Documents are read with Python's `json` module: duplicate object keys keep
  the last value silently, and very large integers or floats follow Python's
  behavior, not any specific other implementation's.
* JSON Merge Patch (RFC 7396) is a different format and is not supported.
* Correctness is checked against the RFC 6901 section 5 and RFC 6902
  appendix A examples plus seeded random round trips (500 pairs, with and
  without guards). It has not been run against an external conformance suite.
