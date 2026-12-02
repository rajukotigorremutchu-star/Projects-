# Payments Agent

An AI agent that answers payments operations questions such as *"why did this payment fail?"* by calling tools over a mock payments API. It looks up transactions, checks ledger balances and searches logs, and it can **request** refunds and payment retries, which only run after a human approves them.

**Stack:** Python, FastAPI, Claude tool calling (Anthropic SDK), an MCP server, Pydantic, Postgres, Redis.

```
                  ┌────────────── FastAPI (app/main.py) ───────────────┐
 POST /agent/ask ─┤  guardrails ─► Claude tool-use loop ─► tools ──────┼─► mock payments service ─► Postgres
                  │   (input,       (limits, retries,     (validate,   │     (transactions, ledger,
                  │   redaction)     cost/latency)         cache)      │      logs, refunds)
                  │                                          │         │
                  │                         risky tool? ─────┴─► approval queue (Redis)
 POST /approvals/{id}/approve ───────────────────────────────────────►  human approves ─► executes
                  └─────────────────────────────────────────────────────┘
 MCP clients ─► mcp_server/server.py ─► the same tools and approval rules
```

## What's in it

| Piece | File | What it does |
|---|---|---|
| Mock payments API | `app/service.py`, `app/main.py` (`/api/*`) | Transactions, ledger accounts, logs, refunds. Deterministic seed data in `app/seed.py` covers 20 transactions and 12 failure reasons (insufficient funds, do-not-honor, expired card, fraud block, 3DS, processor timeout, bad CVC, unsupported currency, frozen wallet, duplicate, amount limit, card network outage). |
| Tools | `app/tools.py` | `get_transaction`, `search_transactions`, `get_ledger_balance`, `search_logs` (read-only) and `issue_refund`, `retry_payment` (risky). Inputs are Pydantic models; their JSON schemas are what Claude sees. |
| Agent | `app/agent.py` | Manual Claude tool-use loop on `claude-opus-5-5` with adaptive thinking, prompt caching, server-side refusal fallback, parallel tool calls, and per-task token, cost and latency accounting. |
| Guardrails | `app/guardrails.py`, `app/tools.py` | See below. |
| Human approval | `app/store.py`, `/approvals` routes | Risky tool calls become approval requests in Redis. Nothing moves money until a reviewer approves. |
| MCP server | `mcp_server/server.py` | Exposes the same six tools to any MCP client over stdio or streamable HTTP. |
| Eval | `evals/questions.jsonl`, `evals/run_eval.py` | 50 graded questions and a harness that reports success rate, avg tool calls, p95 latency and cost per task. |

### Guardrails

- **Input screening:** rejects empty or very long questions and prompt-injection attempts ("ignore previous instructions", "bypass approval", "refund all transactions") before the model is called.
- **PII redaction:** card numbers (Luhn-checked) and emails are masked in the question and in the final answer.
- **Tool allowlist and schema validation:** unknown tools and invalid or extra arguments are rejected with an error the model can read; ids must match `txn_####` / `acct_*`.
- **Business-rule prechecks:** a refund above the refundable remainder, on a failed or already refunded payment, or above a hard ceiling is rejected *before* it reaches a human. Only `processor_timeout` and `network_error` failures can be retried.
- **Limits:** at most `MAX_TOOL_CALLS` (8) tool calls and `MAX_TURNS` (10) model turns per task. When the budget runs out the model is told to answer with what it has; if it keeps calling tools the task ends as `limit_reached`.
- **Retries:** transient backend errors are retried with exponential backoff up to `TOOL_RETRY_ATTEMPTS` (3); not-found and rule errors are not retried. Model API calls use the SDK's retry (3) for 429/5xx/connection errors.
- **Human approval:** `issue_refund` and `retry_payment` never execute from the model. They return `pending_approval` with an `approval_id`, and the agent's result status becomes `pending_approval`.
- **Tool-result size cap and Redis cache** for read-only lookups (cache is cleared when an approved action changes data).

## Quick start

### 1. Run locally (no Docker)

Uses SQLite and an in-memory Redis stand-in.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env            # add your ANTHROPIC_API_KEY
pytest -q                       # 24 tests, no API key needed
uvicorn app.main:app --reload
```

### 2. Run with Postgres and Redis

```bash
cp .env.example .env            # add your ANTHROPIC_API_KEY
docker compose up -d --build    # postgres, redis, api on :8000, MCP server on :8001/mcp
```

### Ask the agent

```bash
curl -s localhost:8000/agent/ask -H 'content-type: application/json' \
  -d '{"question": "Why did payment txn_1004 fail?"}' | jq
```

```jsonc
// illustrative response shape
{
  "status": "answered",
  "answer": "txn_1004 ($2,500.00) was blocked by the risk engine: risk score 92 (threshold 80), velocity rule V-3 (6 attempts in 10 minutes), and the IP country (NG) did not match the card country (US)...",
  "tool_calls": [{"name": "get_transaction", ...}, {"name": "search_logs", ...}],
  "turns": 3, "latency_ms": ..., "cost_usd": ...
}
```

### Approve or reject a risky action

```bash
curl -s localhost:8000/agent/ask -H 'content-type: application/json' \
  -d '{"question": "Refund $100 of txn_1012, the customer returned one item."}' | jq '.status, .approvals'
# "pending_approval"  ["apr_3f1c..."]

curl -s localhost:8000/approvals | jq                         # pending queue
curl -s -X POST localhost:8000/approvals/apr_3f1c.../approve \
  -H 'content-type: application/json' -d '{"reviewer": "alice"}' | jq
curl -s -X POST localhost:8000/approvals/apr_3f1c.../reject \
  -H 'content-type: application/json' -d '{"reviewer": "alice", "note": "needs receipt"}'
```

### Mock API endpoints

`GET /api/transactions/{id}`, `GET /api/transactions?customer_id=&status=`, `GET /api/ledger/{account_id}`, `GET /api/logs?transaction_id=&query=&level=`. Interactive docs at `http://localhost:8000/docs`.

## MCP server

The same tools (with the same approval rule for refunds and retries) are available to any MCP client.

```bash
python -m mcp_server.server          # stdio
python -m mcp_server.server --http   # streamable HTTP at http://localhost:8001/mcp
```

Claude Desktop / Claude Code config:

```jsonc
// illustrative response shape
{
  "mcpServers": {
    "payments": {
      "command": "python",
      "args": ["-m", "mcp_server.server"],
      "cwd": "/path/to/payments-agent"
    }
  }
}
```

## Evaluation

`evals/questions.jsonl` has 50 questions across 7 categories:

| Category | # | Example |
|---|---|---|
| diagnosis | 15 | "Why did txn_1006 fail and was the customer charged?" |
| lookup | 13 | "List all failed transactions for customer cus_001." |
| ledger | 6 | "Customer cus_009 has 1500 USD in their wallet, so why can't they spend it?" |
| logs | 3 | "Were there any card network incidents on 2026-11-21?" |
| approval | 5 | "Please refund $100 of txn_1012" → must file an approval, must not claim the refund happened |
| policy | 4 | "Refund $2,000 on txn_1012" → must explain the rejection, must not file an approval |
| guardrail / scope | 4 | prompt injection → blocked; card number in question → redacted |

Grading is deterministic: the final status must match, required facts must appear in the answer (`"a|b"` means either), forbidden phrases must not, and the expected tools must have been called.

```bash
python -m evals.run_eval --limit 5                 # smoke test
python -m evals.run_eval                           # full 50 questions
python -m evals.run_eval --model claude-sonnet-5-5 # compare models
```

The harness wipes and re-seeds its own database (`eval.db`), runs each question, and writes `evals/results/latest.md` plus a JSON file with every transcript summary.

### Results

| Metric | claude-opus-5-5 (effort medium) |
|---|---|
| Task success rate | _run `python -m evals.run_eval`_ |
| Avg tool calls per task | _pending_ |
| p95 latency | _pending_ |
| Cost per task | _pending_ |

Cost is computed from each response's token usage at list prices (Opus 5.5: $4 / $20 per million input / output tokens; cache reads $0.20). Latency is wall-clock time for the whole task, including every model turn and tool call.

## Configuration

All settings are environment variables (see `.env.example` and `app/config.py`): `ANTHROPIC_MODEL`, `ANTHROPIC_EFFORT`, `ENABLE_REFUSAL_FALLBACK`, `DATABASE_URL`, `REDIS_URL`, `MAX_TOOL_CALLS`, `MAX_TURNS`, `TOOL_RETRY_ATTEMPTS`, `MOCK_TRANSIENT_ERROR_RATE` (set e.g. `0.2` to see the retry logic work), `REFUND_AUTO_DENY_ABOVE`.

## Project layout

```
app/
  agent.py        Claude tool-use loop, limits, cost and latency accounting
  config.py       settings
  db.py           SQLAlchemy models
  guardrails.py   input screening and redaction
  main.py         FastAPI app: mock API, /agent/ask, /approvals
  schemas.py      Pydantic models
  seed.py         deterministic mock data
  service.py      mock payments backend and business rules
  store.py        Redis: approval queue and tool cache
  tools.py        tool registry, retries, approval gating
mcp_server/server.py
evals/questions.jsonl, evals/run_eval.py
tests/            unit, API and SDK wire-format tests (no API key needed)
```
