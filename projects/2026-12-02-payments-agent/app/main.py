"""FastAPI app: the mock payments API, the agent endpoint, and the human approval endpoints."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query

from app import service, store
from app.agent import PaymentsAgent
from app.db import init_db
from app.schemas import (
    AgentResult,
    Approval,
    ApprovalDecision,
    AskRequest,
    LedgerBalanceOut,
    LogOut,
    TransactionOut,
)
from app.seed import seed
from app.tools import execute_approval


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    seed(drop=False)
    yield


app = FastAPI(title="Payments Agent", version="0.1.0", lifespan=lifespan)
_agent: PaymentsAgent | None = None


def get_agent() -> PaymentsAgent:
    global _agent
    if _agent is None:
        _agent = PaymentsAgent()
    return _agent


@app.get("/health")
def health() -> dict:
    store.get_redis().ping()
    return {"ok": True}


# ---------- mock payments API ----------

@app.get("/api/transactions/{transaction_id}", response_model=TransactionOut)
def api_get_transaction(transaction_id: str):
    try:
        return service.get_transaction(transaction_id)
    except service.NotFoundError as e:
        raise HTTPException(404, str(e))


@app.get("/api/transactions", response_model=list[TransactionOut])
def api_search_transactions(customer_id: str | None = None, status: str | None = None,
                            limit: int = Query(10, ge=1, le=50)):
    return service.search_transactions(customer_id, status, limit)


@app.get("/api/ledger/{account_id}", response_model=LedgerBalanceOut)
def api_ledger(account_id: str):
    try:
        return service.get_ledger_balance(account_id)
    except service.NotFoundError as e:
        raise HTTPException(404, str(e))


@app.get("/api/logs", response_model=list[LogOut])
def api_logs(transaction_id: str | None = None, query: str | None = None, level: str | None = None,
             limit: int = Query(20, ge=1, le=100)):
    return service.search_logs(transaction_id, query, level, limit)


# ---------- agent ----------

@app.post("/agent/ask", response_model=AgentResult)
def agent_ask(req: AskRequest):
    return get_agent().ask(req.question)


# ---------- human approval ----------

@app.get("/approvals", response_model=list[Approval])
def approvals_pending():
    return store.list_pending()


@app.get("/approvals/{approval_id}", response_model=Approval)
def approval_get(approval_id: str):
    a = store.get_approval(approval_id)
    if a is None:
        raise HTTPException(404, "approval not found")
    return a


def _pending_or_409(approval_id: str) -> Approval:
    a = approval_get(approval_id)
    if a.status != "pending":
        raise HTTPException(409, f"approval is already {a.status}")
    return a


@app.post("/approvals/{approval_id}/approve", response_model=Approval)
def approval_approve(approval_id: str, decision: ApprovalDecision):
    return execute_approval(_pending_or_409(approval_id), decision.reviewer)


@app.post("/approvals/{approval_id}/reject", response_model=Approval)
def approval_reject(approval_id: str, decision: ApprovalDecision):
    a = _pending_or_409(approval_id)
    a.status, a.decided_by, a.error = "rejected", decision.reviewer, decision.note
    store.save_approval(a)
    return a
