# tracelint — lint LLM agent run traces for loops, dangling tool calls and budget overruns

## Problem

Tool-using agents fail in ways that a final-answer eval does not show: the
agent calls the same search five times, ping-pongs between two tools, issues
a tool call and answers before the result arrives, tells the user "your refund
was issued" after the refund tool returned a 503, or burns through its token
budget. These failures are visible in the run trace, but traces are long and
nobody reads them all.

`tracelint` reads agent traces as JSON Lines and applies structural rules to
each run, the way a code linter applies rules to source files. It reports
findings with run id, event sequence number and severity, and exits non-zero
for CI when findings reach a chosen severity.

## Architecture

```
tracelint/
  trace.py   Event, Run, LoadError    JSONL loading with per-line validation
                                      (bad lines are reported, not fatal),
                                      duplicate seq detection, canonical args,
                                      tool spec loading
  rules.py   Finding, Config, RULES   one function per rule family
  lint.py    lint_runs, Report        run all rules, usage per run, counts,
             should_fail              clean runs, fail threshold
  cli.py     python -m tracelint      text or JSON output, exit codes 0/1/2
data/
  traces.jsonl  8 hand-written runs (2 clean, 6 with known faults) + 1 malformed line
  tools.json    tool spec: required and allowed argument names per tool
```

Rules:

| Id | Name | Severity | Fires when |
|----|------|----------|------------|
| TL001 | dangling-call | error | a tool call never gets a result |
| TL002 | orphan-result | error | a result has no earlier call with that `call_id` |
| TL003 | duplicate-result | warning | one call gets more than one result |
| TL004 | repeated-call | warning | same tool with identical arguments (key order ignored) ≥ `--repeat-threshold` times |
| TL005 | call-cycle | warning | a block of 2..`--cycle-max-period` calls repeats back to back ≥ `--cycle-min-repeats` times |
| TL006 | ignored-error | warning | a tool fails and that tool is never called again before the final answer |
| TL007 | no-final | error | the run has no final answer |
| TL008 | after-final | warning | a tool call or second final after the first final answer |
| TL009 | step-budget | error | more than `--max-tool-calls` tool calls |
| TL010 | token-budget | error | input + output tokens over `--token-budget` |
| TL011 | cost-budget | error | cost from `--price-in/--price-out` (per 1k tokens) over `--cost-budget` |
| TL012 | unknown-tool | error | with `--tools`: tool not in the spec |
| TL013 | bad-args | error | with `--tools`: required argument missing or argument not allowed |

## Setup

```bash
cd projects/2026-12-25-agent-trace-linter
pip install -r requirements.txt   # only pytest; the package is stdlib-only
python -m pytest -q
```

## Usage

Trace format, one event per line (`seq` orders events within a run):

```json
{"run_id": "r1", "seq": 3, "type": "tool_call", "call_id": "c1", "tool": "get_weather", "args": {"city": "Oslo"}}
{"run_id": "r1", "seq": 4, "type": "tool_result", "call_id": "c1", "ok": true, "content": "2C"}
{"run_id": "r1", "seq": 5, "type": "assistant", "tokens_in": 510, "tokens_out": 40}
{"run_id": "r1", "seq": 6, "type": "final", "content": "About 2C."}
```

```bash
python -m tracelint data/traces.jsonl --tools data/tools.json
python -m tracelint data/traces.jsonl --token-budget 4000 --fail-on warning --json
python -m tracelint data/traces.jsonl --disable TL006 --disable call-cycle
```

Output on the sample data with the tool spec (produced by this code):

```
line 21: load-error: invalid JSON: Expecting ',' delimiter
cycle-search-open [seq 3] warning TL004 repeated-call: search_docs({"query":"INC-88 postmortem"}) called 3 times with identical arguments
cycle-search-open [seq 3] warning TL005 call-cycle: cycle [search_docs -> open_page] repeated 3 times
cycle-search-open [seq 6] warning TL004 repeated-call: open_page({"path":"/pm/88"}) called 3 times with identical arguments
dangling-ticket [seq 3] error TL001 dangling-call: tool call 'c1' (create_ticket) never got a result
ignored-refund-error [seq 7] warning TL006 ignored-error: refund_order failed (503 payments upstream unavailable) and was never retried before the final answer
loop-search [seq 3] warning TL004 repeated-call: search_docs({"query":"rotate signing key"}) called 4 times with identical arguments
no-final-bad-tools [seq 3] error TL012 unknown-tool: tool 'run_sql' is not in the tool spec
no-final-bad-tools [seq 6] error TL013 bad-args: lookup_order missing required argument(s): order_id
no-final-bad-tools [seq 6] error TL013 bad-args: lookup_order got unexpected argument(s): id
no-final-bad-tools [seq 8] error TL007 no-final: run ended without a final answer
orphan-results [seq 5] warning TL003 duplicate-result: call 'c1' got more than one result
orphan-results [seq 6] error TL002 orphan-result: result for 'c9' has no earlier tool call

8 runs, 2 clean, 6 errors, 6 warnings, 1 load errors
```

Exit codes: `0` nothing at or above `--fail-on` (default `error`), `1`
findings at or above it (load errors count as errors), `2` unreadable input.

## Design decisions

- **Structure only.** Rules use call ids, tool names, arguments and token
  counts. They never parse the agent's prose, so they are deterministic and
  need no model.
- **Canonical arguments.** Arguments are compared as sorted-key JSON, so
  `{"q": "x", "k": 5}` and `{"k": 5, "q": "x"}` count as the same call.
- **Cycles must be primitive blocks.** `A A A A` is a repeat (TL004), not a
  period-2 cycle; `A B A C` repeated is reported once as a period-4 cycle,
  not also as shorter cycles. Spans already reported are skipped.
- **Bad lines do not stop the run.** One truncated line in a large trace file
  should not hide findings in every other run, so loading keeps going and
  reports the line number.
- **Severity split.** Protocol violations and hard budgets are errors; loops,
  cycles and ignored errors are warnings because they are sometimes
  legitimate (polling a job status, a deliberately skipped optional tool).

## Limitations

- The sample data is 8 hand-written runs designed to trigger each rule. The
  rules have not been measured against real production traces, so their
  precision and recall on real agents are unknown.
- TL006 cannot tell whether the final answer acknowledged the failure; an
  agent that correctly says "the refund failed, please retry later" is still
  flagged. Retries count only if they use the same tool name.
- TL004 and TL005 match exact arguments; a loop that changes a page number or
  rephrases a query slightly is not detected.
- Tool spec checks cover argument names only, not types or value ranges (it
  is not a full JSON Schema validator).
- Cost uses one input and one output price for the whole file; mixed-model
  runs need separate files or pre-computed costs.
- Traces from real frameworks (OpenAI, Anthropic, LangChain, OpenTelemetry
  spans) need a converter into this event format; none is included.
