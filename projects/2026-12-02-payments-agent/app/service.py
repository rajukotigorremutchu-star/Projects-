"""The mock payments backend. The FastAPI routes, the agent tools and the MCP server all call this."""

import random
import uuid
from datetime import datetime, timezone

from sqlalchemy import select

from app.config import get_settings
from app.db import LedgerAccount, LogEntry, Refund, SessionLocal, Transaction
from app.schemas import LedgerBalanceOut, LogOut, RefundOut, TransactionOut


class NotFoundError(Exception):
    pass


class BusinessRuleError(Exception):
    """A request the backend refuses on business grounds (not retryable)."""


class TransientError(Exception):
    """A simulated temporary failure (retryable)."""


def _maybe_fail(op: str) -> None:
    rate = get_settings().mock_transient_error_rate
    if rate and random.random() < rate:
        raise TransientError(f"{op}: upstream temporarily unavailable (simulated)")


def _txn_out(t: Transaction) -> TransactionOut:
    return TransactionOut(
        id=t.id, customer_id=t.customer_id, merchant_account_id=t.merchant_account_id,
        source_account_id=t.source_account_id, amount=float(t.amount), currency=t.currency,
        status=t.status, method=t.method, card_last4=t.card_last4, failure_code=t.failure_code,
        failure_message=t.failure_message, refunded_amount=float(t.refunded_amount or 0),
        risk_score=t.risk_score, created_at=t.created_at,
    )


def get_transaction(transaction_id: str) -> TransactionOut:
    _maybe_fail("get_transaction")
    with SessionLocal() as s:
        t = s.get(Transaction, transaction_id)
        if t is None:
            raise NotFoundError(f"transaction {transaction_id} not found")
        return _txn_out(t)


def search_transactions(customer_id: str | None = None, status: str | None = None,
                        limit: int = 10) -> list[TransactionOut]:
    _maybe_fail("search_transactions")
    with SessionLocal() as s:
        q = select(Transaction).order_by(Transaction.created_at)
        if customer_id:
            q = q.where(Transaction.customer_id == customer_id)
        if status:
            q = q.where(Transaction.status == status)
        return [_txn_out(t) for t in s.scalars(q.limit(limit))]


def get_ledger_balance(account_id: str) -> LedgerBalanceOut:
    _maybe_fail("get_ledger_balance")
    with SessionLocal() as s:
        a = s.get(LedgerAccount, account_id)
        if a is None:
            raise NotFoundError(f"ledger account {account_id} not found")
        return LedgerBalanceOut(account_id=a.id, owner_id=a.owner_id, kind=a.kind, currency=a.currency,
                                balance=float(a.balance), available=float(a.available), status=a.status)


def search_logs(transaction_id: str | None = None, query: str | None = None, level: str | None = None,
                limit: int = 20) -> list[LogOut]:
    _maybe_fail("search_logs")
    with SessionLocal() as s:
        q = select(LogEntry).order_by(LogEntry.ts, LogEntry.id)
        if transaction_id:
            q = q.where(LogEntry.transaction_id == transaction_id)
        if level:
            q = q.where(LogEntry.level == level)
        if query:
            q = q.where(LogEntry.message.ilike(f"%{query}%"))
        return [LogOut(ts=l.ts, level=l.level, service=l.service, transaction_id=l.transaction_id,
                       message=l.message) for l in s.scalars(q.limit(limit))]


REFUNDABLE = {"succeeded", "partially_refunded"}
RETRYABLE_CODES = {"processor_timeout", "network_error"}


def check_refund(transaction_id: str, amount: float) -> Transaction:
    """Validate a refund without executing it. Raises on any rule violation."""
    with SessionLocal() as s:
        t = s.get(Transaction, transaction_id)
        if t is None:
            raise NotFoundError(f"transaction {transaction_id} not found")
        if t.status not in REFUNDABLE:
            raise BusinessRuleError(f"transaction {transaction_id} has status '{t.status}' and cannot be refunded")
        remaining = round(float(t.amount) - float(t.refunded_amount or 0), 2)
        if amount > remaining + 1e-9:
            raise BusinessRuleError(
                f"refund {amount:.2f} exceeds refundable remainder {remaining:.2f} {t.currency}")
        if amount > get_settings().refund_auto_deny_above:
            raise BusinessRuleError("refund exceeds the maximum the agent may request; escalate to finance")
        return t


def issue_refund(transaction_id: str, amount: float, reason: str, approved_by: str) -> RefundOut:
    check_refund(transaction_id, amount)
    with SessionLocal() as s:
        t = s.get(Transaction, transaction_id)
        merchant = s.get(LedgerAccount, t.merchant_account_id)
        t.refunded_amount = round(float(t.refunded_amount or 0) + amount, 2)
        t.status = "refunded" if abs(float(t.refunded_amount) - float(t.amount)) < 1e-9 else "partially_refunded"
        merchant.balance = round(float(merchant.balance) - amount, 2)
        merchant.available = round(float(merchant.available) - amount, 2)
        rid = f"re_{uuid.uuid4().hex[:8]}"
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        s.add(Refund(id=rid, transaction_id=t.id, amount=amount, reason=reason, approved_by=approved_by,
                     created_at=now))
        s.add(LogEntry(ts=now, level="INFO", service="refunds", transaction_id=t.id,
                       message=f"refund {rid} {amount:.2f} {t.currency} approved by {approved_by}: {reason}"))
        s.commit()
        return RefundOut(refund_id=rid, transaction_id=t.id, amount=amount, currency=t.currency, new_status=t.status)


def check_retry(transaction_id: str) -> Transaction:
    with SessionLocal() as s:
        t = s.get(Transaction, transaction_id)
        if t is None:
            raise NotFoundError(f"transaction {transaction_id} not found")
        if t.status != "failed" or t.failure_code not in RETRYABLE_CODES:
            raise BusinessRuleError(
                f"transaction {transaction_id} ({t.status}, {t.failure_code}) is not retryable; "
                f"only failures with codes {sorted(RETRYABLE_CODES)} can be retried")
        return t


def retry_payment(transaction_id: str, reason: str, approved_by: str) -> TransactionOut:
    check_retry(transaction_id)
    with SessionLocal() as s:
        t = s.get(Transaction, transaction_id)
        t.status, t.failure_code, t.failure_message = "succeeded", None, None
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        s.add(LogEntry(ts=now, level="INFO", service="gateway", transaction_id=t.id,
                       message=f"manual retry approved by {approved_by} succeeded: {reason}"))
        s.commit()
        return _txn_out(t)
