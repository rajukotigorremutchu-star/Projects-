import json

from app import service, store
from app.config import get_settings
from app.db import SessionLocal, Transaction
from app.tools import TOOLS, anthropic_tool_specs, execute_approval, run_tool


def test_specs_are_valid_shapes():
    specs = anthropic_tool_specs()
    assert {s["name"] for s in specs} == set(TOOLS)
    for s in specs:
        assert s["input_schema"]["type"] == "object"
        assert s["description"]


def test_get_transaction():
    out = run_tool("get_transaction", {"transaction_id": "txn_1001"})
    assert not out.is_error
    data = json.loads(out.content)
    assert data["failure_code"] == "insufficient_funds"


def test_not_found_and_validation():
    assert "not found" in run_tool("get_transaction", {"transaction_id": "txn_9999"}).content
    bad = run_tool("get_transaction", {"transaction_id": "DROP TABLE"})
    assert bad.is_error and "invalid input" in bad.content
    assert run_tool("get_transaction", {"transaction_id": "txn_1001", "x": 1}).is_error
    assert "unknown tool" in run_tool("delete_everything", {}).content


def test_logs_and_ledger():
    logs = json.loads(run_tool("search_logs", {"transaction_id": "txn_1004"}).content)
    assert any("velocity" in l["message"] for l in logs)
    bal = json.loads(run_tool("get_ledger_balance", {"account_id": "acct_w_009"}).content)
    assert bal["status"] == "frozen" and bal["available"] == 0


def test_transient_errors_are_retried_then_give_up():
    get_settings().mock_transient_error_rate = 1.0
    out = run_tool("search_logs", {"query": "visa"})
    assert out.is_error and out.record.attempts == get_settings().tool_retry_attempts


def test_cache_hit_skips_backend(monkeypatch):
    run_tool("get_transaction", {"transaction_id": "txn_1012"})
    def boom(**_):
        raise AssertionError("backend should not be called on a cache hit")

    monkeypatch.setattr(TOOLS["get_transaction"], "fn", boom)
    assert not run_tool("get_transaction", {"transaction_id": "txn_1012"}).is_error


def test_refund_needs_approval_and_does_not_execute():
    out = run_tool("issue_refund", {"transaction_id": "txn_1012", "amount": 100, "reason": "returned item"})
    assert not out.is_error and out.record.approval_id
    with SessionLocal() as s:
        assert float(s.get(Transaction, "txn_1012").refunded_amount) == 0
    assert [a.id for a in store.list_pending()] == [out.record.approval_id]


def test_refund_policy_rejections():
    over = run_tool("issue_refund", {"transaction_id": "txn_1012", "amount": 2000, "reason": "too much"})
    assert over.is_error and "exceeds" in over.content
    failed = run_tool("issue_refund", {"transaction_id": "txn_1001", "amount": 10, "reason": "nope"})
    assert failed.is_error and "cannot be refunded" in failed.content
    assert store.list_pending() == []


def test_approved_refund_executes():
    out = run_tool("issue_refund", {"transaction_id": "txn_1014", "amount": 30, "reason": "defective"})
    approval = store.get_approval(out.record.approval_id)
    done = execute_approval(approval, "alice")
    assert done.status == "executed" and done.result["new_status"] == "refunded"
    with SessionLocal() as s:
        assert float(s.get(Transaction, "txn_1014").refunded_amount) == 50


def test_retry_rules():
    assert run_tool("retry_payment", {"transaction_id": "txn_1001", "reason": "try"}).is_error
    ok = run_tool("retry_payment", {"transaction_id": "txn_1006", "reason": "processor recovered"})
    assert ok.record.approval_id
