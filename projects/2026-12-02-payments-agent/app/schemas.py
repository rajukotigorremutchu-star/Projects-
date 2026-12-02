"""Pydantic models: tool inputs/outputs, API payloads, and agent results."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

TxnId = Field(pattern=r"^txn_[0-9]{4}$", description="Transaction id, e.g. txn_1001")


# ---------- tool inputs (also used to build the JSON schemas sent to Claude) ----------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GetTransactionInput(_Strict):
    transaction_id: str = TxnId


class SearchTransactionsInput(_Strict):
    customer_id: str | None = Field(default=None, description="Filter by customer id, e.g. cus_001")
    status: Literal["succeeded", "failed", "pending", "refunded", "partially_refunded"] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class GetLedgerBalanceInput(_Strict):
    account_id: str = Field(pattern=r"^acct_[a-z0-9_]+$", description="Ledger account id, e.g. acct_w_001")


class SearchLogsInput(_Strict):
    transaction_id: str | None = Field(default=None, description="Only logs for this transaction")
    query: str | None = Field(default=None, max_length=200, description="Case-insensitive substring match on the message")
    level: Literal["INFO", "WARN", "ERROR"] | None = None
    limit: int = Field(default=20, ge=1, le=100)


class IssueRefundInput(_Strict):
    transaction_id: str = TxnId
    amount: float = Field(gt=0, description="Amount to refund, in the transaction currency")
    reason: str = Field(min_length=3, max_length=300)


class RetryPaymentInput(_Strict):
    transaction_id: str = TxnId
    reason: str = Field(min_length=3, max_length=300)


# ---------- tool outputs ----------

class TransactionOut(BaseModel):
    id: str
    customer_id: str
    merchant_account_id: str
    source_account_id: str | None
    amount: float
    currency: str
    status: str
    method: str
    card_last4: str | None
    failure_code: str | None
    failure_message: str | None
    refunded_amount: float
    risk_score: int
    created_at: datetime


class LedgerBalanceOut(BaseModel):
    account_id: str
    owner_id: str
    kind: str
    currency: str
    balance: float
    available: float
    status: str


class LogOut(BaseModel):
    ts: datetime
    level: str
    service: str
    transaction_id: str | None
    message: str


class RefundOut(BaseModel):
    refund_id: str
    transaction_id: str
    amount: float
    currency: str
    new_status: str


# ---------- agent / API payloads ----------

class AskRequest(BaseModel):
    question: str = Field(min_length=1)


class ToolCallRecord(BaseModel):
    name: str
    input: dict
    ok: bool
    attempts: int = 1
    duration_ms: float = 0
    result_preview: str = ""
    approval_id: str | None = None


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


class AgentResult(BaseModel):
    status: Literal["answered", "pending_approval", "blocked", "limit_reached", "refused", "error"]
    answer: str
    tool_calls: list[ToolCallRecord] = []
    approvals: list[str] = []
    turns: int = 0
    latency_ms: float = 0
    usage: Usage = Usage()
    cost_usd: float = 0
    model: str = ""


class Approval(BaseModel):
    id: str
    tool: str
    input: dict
    question: str
    status: Literal["pending", "approved", "rejected", "executed", "failed"] = "pending"
    created_at: datetime
    decided_by: str | None = None
    result: dict | None = None
    error: str | None = None


class ApprovalDecision(BaseModel):
    reviewer: str = Field(min_length=1, max_length=64)
    note: str | None = None
