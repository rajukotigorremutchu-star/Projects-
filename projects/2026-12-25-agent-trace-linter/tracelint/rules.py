"""Lint rules over a single agent run.

Each rule is a function ``(run, config) -> list[Finding]``. Rules only look at
the structure of the trace (call ids, tool names, arguments, token counts);
they never judge whether the agent's text is correct.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Callable

from tracelint.trace import Event, Run, canonical_args

ERROR = "error"
WARNING = "warning"
SEVERITY_RANK = {WARNING: 1, ERROR: 2}


@dataclass(frozen=True)
class Finding:
    rule: str
    name: str
    severity: str
    run_id: str
    message: str
    seq: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "rule": self.rule,
            "name": self.name,
            "severity": self.severity,
            "run_id": self.run_id,
            "seq": self.seq,
            "message": self.message,
        }


@dataclass
class Config:
    max_tool_calls: int = 20
    repeat_threshold: int = 3
    cycle_max_period: int = 4
    cycle_min_repeats: int = 3
    token_budget: int | None = None
    cost_budget: float | None = None
    price_in_per_1k: float = 0.0
    price_out_per_1k: float = 0.0
    tool_specs: dict[str, dict[str, Any]] | None = None


def _signature(event: Event) -> tuple[str, str]:
    return event.get("tool"), canonical_args(event.get("args", {}))


def dangling_calls(run: Run, config: Config) -> list[Finding]:
    answered = {e.get("call_id") for e in run.tool_results}
    return [
        Finding("TL001", "dangling-call", ERROR, run.run_id,
                f"tool call {e.get('call_id')!r} ({e.get('tool')}) never got a result", e.seq)
        for e in run.tool_calls
        if e.get("call_id") not in answered
    ]


def orphan_and_duplicate_results(run: Run, config: Config) -> list[Finding]:
    findings: list[Finding] = []
    issued: set[str] = set()
    answered: set[str] = set()
    for e in run.events:
        call_id = e.get("call_id")
        if e.type == "tool_call":
            issued.add(call_id)
        elif e.type == "tool_result":
            if call_id not in issued:
                findings.append(Finding("TL002", "orphan-result", ERROR, run.run_id,
                                        f"result for {call_id!r} has no earlier tool call", e.seq))
            elif call_id in answered:
                findings.append(Finding("TL003", "duplicate-result", WARNING, run.run_id,
                                        f"call {call_id!r} got more than one result", e.seq))
            answered.add(call_id)
    return findings


def repeated_calls(run: Run, config: Config) -> list[Finding]:
    calls = run.tool_calls
    counts = Counter(_signature(e) for e in calls)
    findings = []
    for (tool, args), count in counts.items():
        if count >= config.repeat_threshold:
            first = next(e for e in calls if _signature(e) == (tool, args))
            findings.append(Finding("TL004", "repeated-call", WARNING, run.run_id,
                                    f"{tool}({args}) called {count} times with identical arguments",
                                    first.seq))
    return findings


def _is_primitive(block: list) -> bool:
    """True if ``block`` is not itself a repetition of a shorter block."""
    n = len(block)
    return not any(n % p == 0 and block == block[:p] * (n // p) for p in range(1, n))


def call_cycles(run: Run, config: Config) -> list[Finding]:
    """Detect a block of 2..max_period distinct-ish calls repeated back to back."""
    calls = run.tool_calls
    sigs = [_signature(e) for e in calls]
    covered: set[int] = set()
    findings = []
    for period in range(2, config.cycle_max_period + 1):
        i = 0
        while i + period <= len(sigs):
            block = sigs[i:i + period]
            if i in covered or not _is_primitive(block):
                i += 1
                continue
            repeats = 1
            while sigs[i + repeats * period:i + (repeats + 1) * period] == block:
                repeats += 1
            if repeats >= config.cycle_min_repeats:
                span = range(i, i + repeats * period)
                covered.update(span)
                tools = " -> ".join(tool for tool, _ in block)
                findings.append(Finding("TL005", "call-cycle", WARNING, run.run_id,
                                        f"cycle [{tools}] repeated {repeats} times", calls[i].seq))
                i += repeats * period
            else:
                i += 1
    return findings


def ignored_errors(run: Run, config: Config) -> list[Finding]:
    """A failed tool result whose tool is never called again before a final answer."""
    if not any(e.type == "final" for e in run.events):
        return []
    calls_by_id = {e.get("call_id"): e for e in run.tool_calls}
    findings = []
    for result in run.tool_results:
        if result.get("ok"):
            continue
        call = calls_by_id.get(result.get("call_id"))
        if call is None:
            continue
        retried = any(e.type == "tool_call" and e.get("tool") == call.get("tool") and e.seq > result.seq
                      for e in run.events)
        if not retried:
            error = str(result.get("error", "unknown error"))[:80]
            findings.append(Finding("TL006", "ignored-error", WARNING, run.run_id,
                                    f"{call.get('tool')} failed ({error}) and was never retried "
                                    "before the final answer", result.seq))
    return findings


def final_answer(run: Run, config: Config) -> list[Finding]:
    finals = [e for e in run.events if e.type == "final"]
    if not finals:
        last = run.events[-1].seq if run.events else None
        return [Finding("TL007", "no-final", ERROR, run.run_id, "run ended without a final answer", last)]
    findings = []
    first_final = finals[0].seq
    for e in run.events:
        if e.seq > first_final and e.type in ("tool_call", "final"):
            findings.append(Finding("TL008", "after-final", WARNING, run.run_id,
                                    f"{e.type} after the final answer at seq {first_final}", e.seq))
    return findings


def step_budget(run: Run, config: Config) -> list[Finding]:
    n = len(run.tool_calls)
    if n > config.max_tool_calls:
        return [Finding("TL009", "step-budget", ERROR, run.run_id,
                        f"{n} tool calls exceeds the limit of {config.max_tool_calls}")]
    return []


def run_usage(run: Run, config: Config) -> dict[str, float]:
    tokens_in = sum(e.get("tokens_in", 0) for e in run.events)
    tokens_out = sum(e.get("tokens_out", 0) for e in run.events)
    cost = tokens_in / 1000 * config.price_in_per_1k + tokens_out / 1000 * config.price_out_per_1k
    return {"tokens_in": tokens_in, "tokens_out": tokens_out, "cost": round(cost, 6)}


def token_and_cost_budget(run: Run, config: Config) -> list[Finding]:
    usage = run_usage(run, config)
    total = usage["tokens_in"] + usage["tokens_out"]
    findings = []
    if config.token_budget is not None and total > config.token_budget:
        findings.append(Finding("TL010", "token-budget", ERROR, run.run_id,
                                f"{total} tokens exceeds the budget of {config.token_budget}"))
    if config.cost_budget is not None and usage["cost"] > config.cost_budget:
        findings.append(Finding("TL011", "cost-budget", ERROR, run.run_id,
                                f"cost {usage['cost']:.4f} exceeds the budget of {config.cost_budget:.4f}"))
    return findings


def tool_contract(run: Run, config: Config) -> list[Finding]:
    specs = config.tool_specs
    if specs is None:
        return []
    findings = []
    for e in run.tool_calls:
        tool = e.get("tool")
        spec = specs.get(tool)
        if spec is None:
            findings.append(Finding("TL012", "unknown-tool", ERROR, run.run_id,
                                    f"tool {tool!r} is not in the tool spec", e.seq))
            continue
        args = set(e.get("args", {}))
        missing = sorted(spec["required"] - args)
        if missing:
            findings.append(Finding("TL013", "bad-args", ERROR, run.run_id,
                                    f"{tool} missing required argument(s): {', '.join(missing)}", e.seq))
        if spec["properties"] is not None:
            extra = sorted(args - spec["properties"])
            if extra:
                findings.append(Finding("TL013", "bad-args", ERROR, run.run_id,
                                        f"{tool} got unexpected argument(s): {', '.join(extra)}", e.seq))
    return findings


RULES: list[Callable[[Run, Config], list[Finding]]] = [
    dangling_calls,
    orphan_and_duplicate_results,
    repeated_calls,
    call_cycles,
    ignored_errors,
    final_answer,
    step_budget,
    token_and_cost_budget,
    tool_contract,
]
