from helpers import assistant, call, fail, final, make_run, ok

from tracelint.rules import (
    Config, call_cycles, dangling_calls, final_answer, ignored_errors,
    orphan_and_duplicate_results, repeated_calls, run_usage, step_budget,
    token_and_cost_budget, tool_contract,
)

CFG = Config()


def rules_of(findings):
    return [f.rule for f in findings]


def test_dangling_call_reported_once_per_unanswered_call():
    run = make_run(call("c1", "a"), ok("c1"), call("c2", "b"), final())
    found = dangling_calls(run, CFG)
    assert rules_of(found) == ["TL001"] and found[0].seq == 3


def test_orphan_and_duplicate_results():
    run = make_run(ok("c0"), call("c1", "a"), ok("c1"), ok("c1"), final())
    found = orphan_and_duplicate_results(run, CFG)
    assert [(f.rule, f.seq) for f in found] == [("TL002", 1), ("TL003", 4)]


def test_result_before_its_call_is_an_orphan():
    run = make_run(ok("c1"), call("c1", "a"), final())
    assert rules_of(orphan_and_duplicate_results(run, CFG)) == ["TL002"]


def test_repeated_calls_use_canonical_args_and_threshold():
    events = [call(f"c{i}", "search", q="x", k=5) for i in range(2)]
    events.append(("tool_call", {"call_id": "c9", "tool": "search", "args": {"k": 5, "q": "x"}}))
    assert rules_of(repeated_calls(make_run(*events), CFG)) == ["TL004"]
    assert repeated_calls(make_run(*events), Config(repeat_threshold=4)) == []


def test_different_args_are_not_repeats():
    run = make_run(*[call(f"c{i}", "search", page=i) for i in range(5)])
    assert repeated_calls(run, CFG) == []


def test_cycle_of_two_tools_detected():
    events = []
    for i in range(3):
        events += [call(f"s{i}", "search", q="x"), call(f"o{i}", "open", p="/a")]
    events.append(call("z", "other"))
    found = call_cycles(make_run(*events), CFG)
    assert len(found) == 1 and "[search -> open] repeated 3 times" in found[0].message


def test_cycle_needs_min_repeats_and_ignores_single_tool_runs():
    two = [call("a", "s"), call("b", "o"), call("c", "s"), call("d", "o")]
    assert call_cycles(make_run(*two), CFG) == []
    same = [call(f"c{i}", "s") for i in range(8)]
    assert call_cycles(make_run(*same), CFG) == []


def test_period_four_cycle_not_double_reported_as_period_two():
    block = ["a", "b", "a", "c"]
    events = [call(f"c{i}", block[i % 4]) for i in range(12)]
    found = call_cycles(make_run(*events), CFG)
    assert len(found) == 1 and "[a -> b -> a -> c] repeated 3 times" in found[0].message


def test_ignored_error_vs_retried_error():
    ignored = make_run(call("c1", "refund"), fail("c1", "503"), final())
    assert rules_of(ignored_errors(ignored, CFG)) == ["TL006"]
    retried = make_run(call("c1", "refund"), fail("c1"), call("c2", "refund"), ok("c2"), final())
    assert ignored_errors(retried, CFG) == []
    no_final = make_run(call("c1", "refund"), fail("c1"))
    assert ignored_errors(no_final, CFG) == []


def test_missing_final_and_activity_after_final():
    assert rules_of(final_answer(make_run(call("c1", "a"), ok("c1")), CFG)) == ["TL007"]
    run = make_run(final(), call("c1", "a"), ok("c1"), final())
    assert [(f.rule, f.seq) for f in final_answer(run, CFG)] == [("TL008", 2), ("TL008", 4)]


def test_step_budget():
    run = make_run(*[call(f"c{i}", "t", i=i) for i in range(4)])
    assert step_budget(run, Config(max_tool_calls=4)) == []
    assert rules_of(step_budget(run, Config(max_tool_calls=3))) == ["TL009"]


def test_usage_and_budgets():
    run = make_run(assistant(1000, 200), assistant(500, 100), final())
    cfg = Config(price_in_per_1k=0.003, price_out_per_1k=0.015, token_budget=1800, cost_budget=0.009)
    usage = run_usage(run, cfg)
    assert usage == {"tokens_in": 1500, "tokens_out": 300, "cost": 0.009}
    assert token_and_cost_budget(run, cfg) == []
    cfg.token_budget, cfg.cost_budget = 1799, 0.0089
    assert rules_of(token_and_cost_budget(run, cfg)) == ["TL010", "TL011"]


def test_tool_contract_only_with_specs():
    run = make_run(call("c1", "lookup", id="1"), call("c2", "drop_db"), call("c3", "lookup", order_id="2"))
    assert tool_contract(run, CFG) == []
    specs = {"lookup": {"required": {"order_id"}, "properties": {"order_id"}}}
    found = tool_contract(run, Config(tool_specs=specs))
    assert [(f.rule, f.seq) for f in found] == [("TL013", 1), ("TL013", 1), ("TL012", 2)]
