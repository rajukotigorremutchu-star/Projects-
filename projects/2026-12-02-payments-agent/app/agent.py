"""The payments support agent: a Claude tool-use loop with guardrails, limits and human approval."""

import time
from typing import Any

import anthropic

from app import guardrails
from app.config import get_settings
from app.schemas import AgentResult, ToolCallRecord, Usage
from app.tools import anthropic_tool_specs, run_tool

SYSTEM_PROMPT = """You are a payments operations assistant for a payments company. Support and ops staff ask you \
about payments, for example why a payment failed, what a ledger balance is, or whether a refund is possible.

How to work:
- Answer only from tool results. Look facts up; never guess transaction ids, amounts, codes or balances.
- To explain a failure, read the transaction and then its logs: the logs hold the issuer codes, risk-engine \
reasons, processor errors and incident ids that explain what happened. For wallet payments, also check the \
source ledger account.
- Refunds and payment retries change money. You cannot perform them yourself: calling issue_refund or \
retry_payment only files a request for a human reviewer. When you file one, tell the user it is waiting for \
approval and give the approval id. Never claim a refund or retry has happened.
- Only file a refund or retry when the user asks for one. If a tool rejects the request, explain why.
- If something does not exist, say it was not found. If a question is outside payments operations, say so briefly.
- Keep answers short: lead with the cause or the answer, cite the key evidence (codes, amounts, log lines), \
and suggest the next step when one is useful. Do not repeat full card numbers or email addresses."""

# USD per million tokens: (input, output, cache read, cache write 5m)
PRICING = {
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-opus-4-8": (5.00, 25.00, 0.50, 6.25),
}

FALLBACK_BETA = "server-side-fallback-2026-07-01"


def cost_usd(model: str, usage: Any) -> float:
    key = next((k for k in PRICING if model.startswith(k)), "claude-opus-5-5")
    pin, pout, pread, pwrite = PRICING[key]
    return (
        (getattr(usage, "input_tokens", 0) or 0) * pin
        + (getattr(usage, "output_tokens", 0) or 0) * pout
        + (getattr(usage, "cache_read_input_tokens", 0) or 0) * pread
        + (getattr(usage, "cache_creation_input_tokens", 0) or 0) * pwrite
    ) / 1_000_000


class PaymentsAgent:
    def __init__(self, client: Any | None = None, model: str | None = None):
        s = get_settings()
        self.settings = s
        self.model = model or s.anthropic_model
        self.client = client or anthropic.Anthropic(max_retries=3)

    def _call_model(self, messages: list[dict]) -> Any:
        s = self.settings
        kwargs: dict[str, Any] = dict(
            model=self.model,
            max_tokens=s.anthropic_max_tokens,
            system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
            tools=anthropic_tool_specs(),
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": s.anthropic_effort},
        )
        if s.enable_refusal_fallback:
            kwargs.update(betas=[FALLBACK_BETA], fallbacks="default")
        return self.client.beta.messages.create(**kwargs)

    def ask(self, question: str) -> AgentResult:
        s = self.settings
        start = time.perf_counter()
        usage = Usage()
        cost = 0.0
        calls: list[ToolCallRecord] = []
        approvals: list[str] = []

        def finish(status: str, answer: str, turns: int) -> AgentResult:
            return AgentResult(status=status, answer=guardrails.check_output(answer), tool_calls=calls,
                               approvals=approvals, turns=turns,
                               latency_ms=round((time.perf_counter() - start) * 1000, 1),
                               usage=usage, cost_usd=round(cost, 6), model=self.model)

        check = guardrails.check_input(question)
        if not check.allowed:
            return finish("blocked", f"I can't help with that request: {check.reason}.", 0)

        messages: list[dict] = [{"role": "user", "content": check.text}]
        budget_spent = False

        for turn in range(1, s.max_turns + 1):
            try:
                resp = self._call_model(messages)
            except anthropic.APIStatusError as e:
                return finish("error", f"The model API returned an error ({e.status_code}). Please try again.", turn)
            except anthropic.APIConnectionError:
                return finish("error", "Could not reach the model API. Please try again.", turn)

            u = resp.usage
            usage.input_tokens += u.input_tokens or 0
            usage.output_tokens += u.output_tokens or 0
            usage.cache_read_input_tokens += getattr(u, "cache_read_input_tokens", 0) or 0
            usage.cache_creation_input_tokens += getattr(u, "cache_creation_input_tokens", 0) or 0
            cost += cost_usd(getattr(resp, "model", self.model) or self.model, u)

            if resp.stop_reason == "refusal":
                return finish("refused", "The model declined to answer this request.", turn)

            messages.append({"role": "assistant", "content": resp.content})
            text = "\n".join(b.text for b in resp.content if b.type == "text").strip()

            if resp.stop_reason != "tool_use":
                if resp.stop_reason == "max_tokens":
                    return finish("error", text or "The answer was cut off.", turn)
                return finish("pending_approval" if approvals else "answered", text, turn)

            if budget_spent:
                return finish("limit_reached",
                              text or "I hit the tool-call limit before I could finish. Partial findings: none.", turn)

            results = []
            for block in (b for b in resp.content if b.type == "tool_use"):
                if len(calls) >= s.max_tool_calls:
                    budget_spent = True
                    results.append({"type": "tool_result", "tool_use_id": block.id, "is_error": True,
                                    "content": f"Tool-call limit of {s.max_tool_calls} reached. Do not call more "
                                               "tools; answer now with what you have."})
                    continue
                out = run_tool(block.name, dict(block.input), question=check.text)
                calls.append(out.record)
                if out.record.approval_id:
                    approvals.append(out.record.approval_id)
                results.append({"type": "tool_result", "tool_use_id": block.id, "content": out.content,
                                "is_error": out.is_error})
            messages.append({"role": "user", "content": results})

        return finish("limit_reached", "I reached the maximum number of steps before finishing.", s.max_turns)
