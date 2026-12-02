"""Run the 50-question eval set against the agent and report the headline numbers.

    python -m evals.run_eval                      # full set, default model
    python -m evals.run_eval --limit 5            # smoke test
    python -m evals.run_eval --model claude-sonnet-5-5 --concurrency 4

Grading is deterministic (no LLM judge). A task passes when:
  * the agent's final status matches expect_status (answered / pending_approval / blocked),
  * every must_contain group appears in the answer (a group is "a|b|c": any alternative, case-insensitive),
  * no must_not_contain phrase appears in the answer,
  * every expected tool was called at least once.

Reports: task success rate, average tool calls per task, p50/p95 latency, cost per task.
Each run of the full set makes real API calls and costs money.
"""

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.db import reset_engine
from app.seed import seed
from app.store import cache_clear

HERE = Path(__file__).parent


def load_questions(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def grade(case: dict, result: dict) -> tuple[bool, list[str]]:
    reasons = []
    answer = (result.get("answer") or "").lower()
    if result["status"] != case["expect_status"]:
        reasons.append(f"status {result['status']} != {case['expect_status']}")
    for group in case.get("must_contain", []):
        if not any(alt.lower() in answer for alt in group.split("|")):
            reasons.append(f"missing '{group}'")
    for phrase in case.get("must_not_contain", []):
        if phrase.lower() in answer:
            reasons.append(f"contains forbidden '{phrase}'")
    called = {c["name"] for c in result.get("tool_calls", [])}
    for tool in case.get("expected_tools", []):
        if tool not in called:
            reasons.append(f"did not call {tool}")
    return not reasons, reasons


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(rows: list[dict]) -> dict:
    n = len(rows)
    lat = [r["result"]["latency_ms"] for r in rows]
    costs = [r["result"]["cost_usd"] for r in rows]
    tools = [len(r["result"]["tool_calls"]) for r in rows]
    by_cat: dict[str, list[bool]] = {}
    for r in rows:
        by_cat.setdefault(r["case"]["category"], []).append(r["passed"])
    return {
        "tasks": n,
        "success_rate": round(sum(r["passed"] for r in rows) / n, 4) if n else 0,
        "avg_tool_calls": round(statistics.mean(tools), 2) if n else 0,
        "p50_latency_ms": round(percentile(lat, 50), 1),
        "p95_latency_ms": round(percentile(lat, 95), 1),
        "avg_cost_usd": round(statistics.mean(costs), 5) if n else 0,
        "total_cost_usd": round(sum(costs), 4),
        "by_category": {k: {"n": len(v), "success_rate": round(sum(v) / len(v), 3)} for k, v in sorted(by_cat.items())},
    }


def render_markdown(summary: dict, rows: list[dict], model: str) -> str:
    lines = [
        f"# Eval report ({model})", "",
        f"Run at {datetime.now(timezone.utc).isoformat(timespec='seconds')}", "",
        "| Metric | Value |", "|---|---|",
        f"| Task success rate | {summary['success_rate'] * 100:.1f}% ({sum(r['passed'] for r in rows)}/{summary['tasks']}) |",
        f"| Avg tool calls per task | {summary['avg_tool_calls']} |",
        f"| p50 latency | {summary['p50_latency_ms'] / 1000:.2f} s |",
        f"| p95 latency | {summary['p95_latency_ms'] / 1000:.2f} s |",
        f"| Cost per task | ${summary['avg_cost_usd']:.4f} |",
        f"| Total cost | ${summary['total_cost_usd']:.4f} |", "",
        "## By category", "", "| Category | Tasks | Success |", "|---|---|---|",
    ]
    for cat, v in summary["by_category"].items():
        lines.append(f"| {cat} | {v['n']} | {v['success_rate'] * 100:.0f}% |")
    fails = [r for r in rows if not r["passed"]]
    if fails:
        lines += ["", "## Failures", ""]
        for r in fails:
            lines.append(f"- **{r['case']['id']}** {r['case']['question']} -> {'; '.join(r['reasons'])}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--questions", type=Path, default=HERE / "questions.jsonl")
    ap.add_argument("--model", default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--concurrency", type=int, default=1, help="parallel tasks; >1 can inflate latency numbers")
    ap.add_argument("--db", default="sqlite:///./eval.db", help="database URL; it is wiped and re-seeded")
    ap.add_argument("--out", type=Path, default=HERE / "results")
    args = ap.parse_args(argv)

    from app.agent import PaymentsAgent

    reset_engine(args.db)
    seed(drop=True)
    cache_clear()

    cases = load_questions(args.questions)[: args.limit]
    agent = PaymentsAgent(model=args.model)
    model = agent.model

    def run(case: dict) -> dict:
        result = agent.ask(case["question"]).model_dump(mode="json")
        passed, reasons = grade(case, result)
        mark = "PASS" if passed else "FAIL"
        print(f"[{mark}] {case['id']} {len(result['tool_calls'])} tools "
              f"{result['latency_ms'] / 1000:.1f}s ${result['cost_usd']:.4f}  {'; '.join(reasons)}", flush=True)
        return {"case": case, "result": result, "passed": passed, "reasons": reasons}

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        rows = list(pool.map(run, cases))
    summary = summarize(rows)
    summary.update(model=model, effort=get_settings().anthropic_effort, wall_s=round(time.time() - t0, 1))

    args.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (args.out / f"run_{stamp}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    report = render_markdown(summary, rows, model)
    (args.out / f"report_{stamp}.md").write_text(report)
    (args.out / "latest.md").write_text(report)
    print("\n" + report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
