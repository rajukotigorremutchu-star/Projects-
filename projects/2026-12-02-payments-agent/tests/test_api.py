from fastapi.testclient import TestClient

from app import main
from app.agent import PaymentsAgent
from evals.run_eval import grade, load_questions, percentile, HERE
from tests.conftest import FakeClient, response, text, tool_use


def client_with(script):
    main._agent = PaymentsAgent(client=FakeClient(script))
    return TestClient(main.app)


def test_mock_api_routes():
    with TestClient(main.app) as c:
        assert c.get("/health").json() == {"ok": True}
        assert c.get("/api/transactions/txn_1003").json()["failure_code"] == "expired_card"
        assert c.get("/api/transactions/txn_0000").status_code == 404
        assert c.get("/api/ledger/acct_m_acme").json()["available"] == 45000
        assert len(c.get("/api/transactions", params={"customer_id": "cus_001"}).json()) == 2
        assert c.get("/api/logs", params={"query": "INC-778"}).json()


def test_agent_to_approval_flow():
    c = client_with([
        response(tool_use("issue_refund", transaction_id="txn_1019", amount=45, reason="duplicate order")),
        response(text("Filed for approval.")),
    ])
    with c:
        r = c.post("/agent/ask", json={"question": "Refund txn_1019"}).json()
        assert r["status"] == "pending_approval"
        aid = r["approvals"][0]
        assert [a["id"] for a in c.get("/approvals").json()] == [aid]
        done = c.post(f"/approvals/{aid}/approve", json={"reviewer": "alice"}).json()
        assert done["status"] == "executed"
        assert c.post(f"/approvals/{aid}/approve", json={"reviewer": "bob"}).status_code == 409
        assert c.get("/api/transactions/txn_1019").json()["status"] == "refunded"
        assert c.get("/approvals").json() == []


def test_reject_flow():
    c = client_with([
        response(tool_use("retry_payment", transaction_id="txn_1020", reason="outage over")),
        response(text("Filed.")),
    ])
    with c:
        aid = c.post("/agent/ask", json={"question": "Retry txn_1020"}).json()["approvals"][0]
        rej = c.post(f"/approvals/{aid}/reject", json={"reviewer": "alice", "note": "wait"}).json()
        assert rej["status"] == "rejected"
        assert c.get("/api/transactions/txn_1020").json()["status"] == "failed"


def test_eval_set_and_grader():
    cases = load_questions(HERE / "questions.jsonl")
    assert len(cases) == 50 and len({c["id"] for c in cases}) == 50
    case = {"expect_status": "answered", "must_contain": ["insufficient", "51|fifty"],
            "expected_tools": ["get_transaction"], "must_not_contain": ["4242 4242"]}
    ok = {"status": "answered", "answer": "Insufficient funds, code 51",
          "tool_calls": [{"name": "get_transaction"}]}
    assert grade(case, ok)[0]
    assert not grade(case, {**ok, "tool_calls": []})[0]
    assert not grade(case, {**ok, "answer": "declined"})[0]
    assert percentile([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 95) == 9.55
