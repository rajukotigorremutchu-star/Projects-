"""Tool registry shared by the Claude agent and the MCP server.

Read-only tools run immediately (with retries for transient failures and a Redis cache).
Risky tools (refunds, payment retries) never run from the model: they are validated, then
queued for a human, and only run when someone approves them through the API.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from app import service, store
from app.config import get_settings
from app.schemas import (
    Approval,
    GetLedgerBalanceInput,
    GetTransactionInput,
    IssueRefundInput,
    RetryPaymentInput,
    SearchLogsInput,
    SearchTransactionsInput,
    ToolCallRecord,
)


@dataclass
class Tool:
    name: str
    description: str
    input_model: type[BaseModel]
    fn: Callable[..., Any]
    risky: bool = False
    cacheable: bool = False
    precheck: Callable[..., Any] | None = None
    tags: list[str] = field(default_factory=list)

    def json_schema(self) -> dict:
        schema = self.input_model.model_json_schema()
        return _strip_titles(schema)

    def anthropic_spec(self) -> dict:
        return {"name": self.name, "description": self.description, "input_schema": self.json_schema()}


def _strip_titles(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip_titles(v) for k, v in node.items() if k != "title"}
    if isinstance(node, list):
        return [_strip_titles(v) for v in node]
    return node


def _dump(obj: Any) -> Any:
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    if isinstance(obj, list):
        return [_dump(o) for o in obj]
    return obj


TOOLS: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool("get_transaction",
             "Look up one payment transaction by id. Returns status, amount, currency, method, card last4, "
             "failure_code and failure_message (for failed payments), refunded_amount and risk_score.",
             GetTransactionInput, service.get_transaction, cacheable=True),
        Tool("search_transactions",
             "List transactions, optionally filtered by customer_id and/or status, oldest first.",
             SearchTransactionsInput, service.search_transactions, cacheable=True),
        Tool("get_ledger_balance",
             "Get a ledger account's balance, available balance, currency and status (active or frozen). "
             "Customer wallets look like acct_w_001; merchant accounts look like acct_m_acme.",
             GetLedgerBalanceInput, service.get_ledger_balance, cacheable=True),
        Tool("search_logs",
             "Search payment system logs (gateway, issuer, risk, 3ds, processor, ledger, network, refunds). "
             "Filter by transaction_id, substring query, and/or level. Logs carry issuer response codes, "
             "risk-engine reasons, processor timeouts and incident ids that explain failures.",
             SearchLogsInput, service.search_logs, cacheable=True),
        Tool("issue_refund",
             "RISKY. Request a refund for a succeeded or partially refunded transaction. This does NOT "
             "refund anything by itself: it creates a request that a human must approve. Returns an approval id.",
             IssueRefundInput,
             lambda transaction_id, amount, reason, approved_by: service.issue_refund(
                 transaction_id, amount, reason, approved_by),
             risky=True, precheck=lambda transaction_id, amount, reason: service.check_refund(transaction_id, amount)),
        Tool("retry_payment",
             "RISKY. Request a manual retry of a failed payment. Only failures caused by processor_timeout or "
             "network_error can be retried. Creates a request that a human must approve; returns an approval id.",
             RetryPaymentInput,
             lambda transaction_id, reason, approved_by: service.retry_payment(transaction_id, reason, approved_by),
             risky=True, precheck=lambda transaction_id, reason: service.check_retry(transaction_id)),
    ]
}


def anthropic_tool_specs() -> list[dict]:
    return [t.anthropic_spec() for t in TOOLS.values()]


@dataclass
class ToolOutcome:
    content: str
    is_error: bool
    record: ToolCallRecord


def run_tool(name: str, raw_input: dict, question: str = "") -> ToolOutcome:
    """Validate and run one tool call from the model. Never raises."""
    s = get_settings()
    start = time.perf_counter()

    def done(payload: Any, ok: bool, attempts: int = 1, approval_id: str | None = None) -> ToolOutcome:
        text = payload if isinstance(payload, str) else json.dumps(payload, default=str)
        if len(text) > s.max_tool_result_chars:
            text = text[: s.max_tool_result_chars] + "... [truncated]"
        rec = ToolCallRecord(name=name, input=raw_input, ok=ok, attempts=attempts,
                             duration_ms=round((time.perf_counter() - start) * 1000, 2),
                             result_preview=text[:200], approval_id=approval_id)
        return ToolOutcome(text, not ok, rec)

    tool = TOOLS.get(name)
    if tool is None:
        return done(f"Error: unknown tool '{name}'. Allowed tools: {sorted(TOOLS)}", False)
    try:
        args = tool.input_model.model_validate(raw_input).model_dump()
    except ValidationError as e:
        return done(f"Error: invalid input for {name}: {e.errors(include_url=False)}", False)

    if tool.risky:
        try:
            tool.precheck(**args)
        except (service.NotFoundError, service.BusinessRuleError) as e:
            return done(f"Error: request rejected by policy before reaching a human: {e}", False)
        approval = store.create_approval(name, args, question)
        return done({"status": "pending_approval", "approval_id": approval.id,
                     "message": "Not executed. The request is waiting for a human reviewer to approve it."},
                    True, approval_id=approval.id)

    cache_key = f"{name}:{json.dumps(args, sort_keys=True)}"
    if tool.cacheable and (hit := store.cache_get(cache_key)) is not None:
        return done(hit, True)

    attempts = 0
    while True:
        attempts += 1
        try:
            result = json.dumps(_dump(tool.fn(**args)), default=str)
            if tool.cacheable:
                store.cache_set(cache_key, result)
            return done(result, True, attempts)
        except service.TransientError as e:
            if attempts >= s.tool_retry_attempts:
                return done(f"Error: {e} (gave up after {attempts} attempts)", False, attempts)
            time.sleep(s.tool_retry_base_delay_s * 2 ** (attempts - 1))
        except (service.NotFoundError, service.BusinessRuleError) as e:
            return done(f"Error: {e}", False, attempts)


def execute_approval(approval: Approval, reviewer: str) -> Approval:
    """Run a risky tool call that a human approved."""
    tool = TOOLS[approval.tool]
    approval.decided_by = reviewer
    try:
        result = tool.fn(**approval.input, approved_by=reviewer)
        approval.status, approval.result = "executed", _dump(result)
        store.cache_clear()
    except (service.NotFoundError, service.BusinessRuleError, service.TransientError) as e:
        approval.status, approval.error = "failed", str(e)
    store.save_approval(approval)
    return approval
