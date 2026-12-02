"""Runs the agent through the real Anthropic SDK with a mocked HTTP transport, to check the request shape."""

import json

import anthropic
import httpx2 as httpx

from app.agent import FALLBACK_BETA, PaymentsAgent


def _msg(content, stop_reason):
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5",
            "content": content, "stop_reason": stop_reason, "stop_sequence": None,
            "usage": {"input_tokens": 900, "output_tokens": 120, "cache_read_input_tokens": 0,
                      "cache_creation_input_tokens": 0}}


def test_request_shape_over_http():
    bodies, headers = [], []
    replies = [
        _msg([{"type": "thinking", "thinking": "", "signature": "sig"},
              {"type": "tool_use", "id": "toolu_1", "name": "get_transaction",
               "input": {"transaction_id": "txn_1003"}}], "tool_use"),
        _msg([{"type": "text", "text": "The card expired (09/2026)."}], "end_turn"),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        headers.append(request.headers)
        return httpx.Response(200, json=replies[len(bodies) - 1])

    client = anthropic.Anthropic(api_key="test", max_retries=0,
                                 http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = PaymentsAgent(client=client).ask("Why did txn_1003 fail?")

    assert r.status == "answered" and "expired" in r.answer
    first, second = bodies
    assert first["model"] == "claude-opus-5-5"
    assert first["thinking"] == {"type": "adaptive"}
    assert first["output_config"] == {"effort": "medium"}
    assert first["fallbacks"] == "default"
    assert FALLBACK_BETA in headers[0]["anthropic-beta"]
    assert {t["name"] for t in first["tools"]} >= {"get_transaction", "search_logs", "issue_refund"}
    # the assistant turn (including its thinking block) is sent back unchanged, then the tool result
    assert second["messages"][1]["content"][0]["type"] == "thinking"
    assert second["messages"][2]["content"][0] == {
        "type": "tool_result", "tool_use_id": "toolu_1", "is_error": False,
        "content": second["messages"][2]["content"][0]["content"]}
