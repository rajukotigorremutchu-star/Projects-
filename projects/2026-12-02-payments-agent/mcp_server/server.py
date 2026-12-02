"""MCP server exposing the payments tools, so any MCP client (Claude Desktop, Claude Code, ...) can use them.

Read-only tools run directly. Refund and retry tools only file approval requests, exactly as in the agent.

Run over stdio:   python -m mcp_server.server
Run over HTTP:    python -m mcp_server.server --http   (streamable HTTP on :8001/mcp)
"""

import sys

from mcp.server.mcpserver import MCPServer

from app.db import init_db
from app.seed import seed
from app.tools import run_tool

mcp = MCPServer("payments", instructions="Payments operations tools over a mock payments API.")


def _run(name: str, **kwargs) -> str:
    args = {k: v for k, v in kwargs.items() if v is not None}
    return run_tool(name, args, question=f"[mcp] {name}").content


@mcp.tool()
def get_transaction(transaction_id: str) -> str:
    """Look up one payment transaction by id (e.g. txn_1001): status, amount, failure code and message."""
    return _run("get_transaction", transaction_id=transaction_id)


@mcp.tool()
def search_transactions(customer_id: str | None = None, status: str | None = None, limit: int = 10) -> str:
    """List transactions filtered by customer_id and/or status (succeeded, failed, pending, refunded, partially_refunded)."""
    return _run("search_transactions", customer_id=customer_id, status=status, limit=limit)


@mcp.tool()
def get_ledger_balance(account_id: str) -> str:
    """Get a ledger account's balance, available balance and status (e.g. acct_w_001, acct_m_acme)."""
    return _run("get_ledger_balance", account_id=account_id)


@mcp.tool()
def search_logs(transaction_id: str | None = None, query: str | None = None, level: str | None = None,
                limit: int = 20) -> str:
    """Search payment system logs by transaction_id, message substring, and/or level (INFO, WARN, ERROR)."""
    return _run("search_logs", transaction_id=transaction_id, query=query, level=level, limit=limit)


@mcp.tool()
def issue_refund(transaction_id: str, amount: float, reason: str) -> str:
    """Request a refund. Does not move money: it files a request a human must approve via POST /approvals/{id}/approve."""
    return _run("issue_refund", transaction_id=transaction_id, amount=amount, reason=reason)


@mcp.tool()
def retry_payment(transaction_id: str, reason: str) -> str:
    """Request a retry of a failed payment (processor_timeout or network_error only). Needs human approval."""
    return _run("retry_payment", transaction_id=transaction_id, reason=reason)


def main() -> None:
    init_db()
    seed(drop=False)
    if "--http" in sys.argv:
        mcp.run(transport="streamable-http", host="0.0.0.0", port=8001)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
