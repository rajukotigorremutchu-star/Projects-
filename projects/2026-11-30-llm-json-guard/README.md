# jsonguard — parse, repair and validate LLM JSON output (stdlib only)

## Problem
Applications that ask an LLM for structured output get replies that are *almost* JSON: wrapped in a Markdown fence, preceded by "Sure! Here is the JSON:", written as a Python dict, cut off before the last brace, or valid JSON with a field the app does not accept (`"priority": "urgent"`). Calling `json.loads` and failing wastes a model call; accepting anything that parses lets bad data into the app. `jsonguard` sits between the model and the app: it repairs the common syntax mistakes deterministically, validates the result against a schema, and when the reply is still wrong it re-asks the model with the exact errors.

## Architecture
```
model reply ─► strict json.loads ──ok──────────────────────────────┐
                 │ fail                                             │
                 ▼                                                  │
           extract_candidate()   strip ``` fences and prose,        │
                 │               find the first balanced {…} / […]  │
                 ▼                                                  ▼
           strict json.loads ─fail─► repair() ─► strict json.loads ─► validate(schema)
                                                                     │ errors
                                                                     ▼
                                    generate(): re-prompt with errors, up to N attempts
```
- `jsonguard/extract.py` – fence/prose stripping and a string-aware bracket matcher.
- `jsonguard/repair.py` – one left-to-right scan that tracks string state and fixes: single quotes, Python `True/False/None`, unquoted keys, `//` and `/* */` comments, trailing commas, smart quotes, unterminated strings and unclosed brackets. Returns the names of the repairs it applied.
- `jsonguard/schema.py` – a strict subset of JSON Schema (`type`, `properties`, `required`, `additionalProperties`, `enum`, `minimum`, `maximum`, `minLength`, `maxLength`, `pattern`, `items`, `minItems`, `maxItems`). Errors carry paths like `$.tags[1]`.
- `jsonguard/guard.py` – `parse_llm_json`, `check_reply`, the `generate` re-ask loop, and `ScriptedModel`, a deterministic fake model for tests and demos.
- `jsonguard/cli.py` – `check`, `eval` and `retry` commands.
- `data/` – a ticket-triage schema, 11 sample replies with typical failures, the expected `eval` report, and a two-turn retry script.

## Setup
```
pip install -r requirements.txt   # pytest only; runtime is the standard library (Python 3.10+)
```

## Usage
```
python -m jsonguard check data/ticket.schema.json reply.txt          # one reply; exit 0 valid, 1 invalid, 2 bad input
python -m jsonguard eval  data/ticket.schema.json data/replies.jsonl # batch scoring
python -m jsonguard retry data/ticket.schema.json data/retry_script.json
```
On the 11 sample replies, `eval` reports 3 strict JSON, 9 parseable after repair and 7 schema-valid. The two that never parse are a refusal with no JSON and a reply using `NaN`; the two that parse but fail the schema have an out-of-enum priority and missing/extra fields with a malformed `ticket_id`. These replies are hand-written to cover each failure type, so the counts describe the sample, not how often real models make each mistake.

In code, wrap any `prompt -> str` function:
```python
from jsonguard import generate
result = generate(my_model_call, prompt, schema, max_attempts=3)
if result.ok:
    use(result.value)
```
`retry` shows the loop: the first scripted reply is a Python dict with `"priority": "urgent"`; it is repaired, fails the enum, and the second prompt lists that error. The second reply is valid.

Tests: `python -m pytest -q` (28 tests).

## Design decisions
- **Strict first, repair second.** A reply that is already valid JSON is never touched, and every result says whether repair was needed and which repairs ran, so you can monitor how often a model needs help.
- **String-aware scanning.** Repairs only act outside strings, so `"keep // this, True, {a: b,}"` inside a value is preserved. Strings are re-encoded with `json.dumps`, which also escapes raw newlines.
- **Reject `NaN` and `Infinity`.** Python's `json` accepts them by default, but they are not JSON and break other consumers, so the strict parser refuses them.
- **Schema typos fail loudly.** `check_schema` rejects unknown keywords (`maxlength`, `minimun`), unknown types and bad regexes, instead of silently skipping the rule.
- **`bool` is not a number.** Python treats `True` as `1`; the validator does not.
- **Feedback names the errors.** The retry prompt repeats the original prompt, lists the validation errors and includes the schema, rather than a generic "try again".
- **No network in tests.** `ScriptedModel` makes the loop deterministic; any real client fits the `Callable[[str], str]` interface.

## Limitations
- Smart quotes are replaced everywhere, including inside string values where they may have been intended.
- Closing unclosed brackets recovers truncated output only when the cut falls after a complete value; a reply cut after a key or colon still fails, and a recovered reply may be missing fields (the schema catches required ones).
- Only the first JSON value in a reply is used; replies with several objects are not merged.
- The schema subset has no `$ref`, `oneOf`/`anyOf`, `format` or conditional keywords.
- Unquoted values (e.g. `priority: high`) are not guessed into strings; they fail and go to retry.
- Not measured against real model output; the repair list reflects common failure types, not a benchmark.
