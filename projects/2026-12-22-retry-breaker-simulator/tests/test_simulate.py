import pytest

from retrysim.policies import RetryPolicy
from retrysim.simulate import Phase, Scenario, arrivals, compare, load_scenario, percentile, simulate


def test_percentile_nearest_rank():
    assert percentile([], 50) is None
    assert percentile([5, 1, 3, 2, 4], 50) == 3
    assert percentile(list(range(1, 101)), 99) == 99


def test_arrivals_are_deterministic_and_in_range(small_scenario):
    a = arrivals(small_scenario)
    assert a == arrivals(small_scenario)
    assert all(0 < t < small_scenario.duration for t in a)
    assert abs(len(a) - 40 * 30) < 120  # within ~3.5 sd of the Poisson mean


def test_no_retry_sends_one_attempt_per_request(small_scenario):
    r = simulate(small_scenario, RetryPolicy("none"))
    assert r.attempts_sent == r.requests
    assert r.amplification == 1.0
    # healthy phases never fail, the outage phase always does
    outage = sum(1 for t in arrivals(small_scenario) if 10 <= t < 20)
    assert r.requests - r.succeeded == outage


def test_immediate_retries_amplify_load_during_outage(small_scenario):
    base = simulate(small_scenario, RetryPolicy("none"))
    storm = simulate(small_scenario, RetryPolicy("imm", max_attempts=4))
    assert storm.attempts_sent > base.attempts_sent
    assert storm.peak_load > small_scenario.capacity
    assert max(storm.load_by_second[10:20]) > 2 * max(base.load_by_second[10:20])


def test_breaker_cuts_attempts_during_hard_outage(small_scenario):
    plain = simulate(small_scenario, RetryPolicy("j", max_attempts=4, backoff="full_jitter"))
    guarded = simulate(small_scenario, RetryPolicy("jb", max_attempts=4, backoff="full_jitter", use_breaker=True))
    assert guarded.breaker_trips >= 1
    assert guarded.breaker_rejections > 0
    assert guarded.attempts_sent < plain.attempts_sent / 2
    assert guarded.failures_by_reason.get("breaker_open", 0) == guarded.breaker_rejections


def test_budget_bounds_retry_share(small_scenario):
    r = simulate(small_scenario, RetryPolicy("b", max_attempts=4, backoff="full_jitter", budget_ratio=0.1))
    retries = r.attempts_sent - (r.requests - r.breaker_rejections)
    assert retries <= 0.1 * r.requests + 10  # initial bucket holds 10 tokens
    assert r.budget_denials > 0


def test_deadline_stops_retries():
    s = Scenario(duration=5, rate=10, capacity=1000, timeout=1.0, seed=1,
                 phases=(Phase(0, 100, 1.0, mode="timeout"),))
    r = simulate(s, RetryPolicy("d", max_attempts=10, backoff="fixed", base=0.5, deadline=2.0))
    assert r.succeeded == 0
    assert set(r.failures_by_reason) == {"deadline"}
    assert r.attempts_sent == 2 * r.requests  # 0 -> 1.0 timeout, +0.5 -> retry at 1.5, next would be 3.0


def test_simulation_is_reproducible(small_scenario):
    p = RetryPolicy("j", max_attempts=4, backoff="decorrelated_jitter")
    assert simulate(small_scenario, p).summary() == simulate(small_scenario, p).summary()


def test_recovery_measured_after_outage(small_scenario):
    r = simulate(small_scenario, RetryPolicy("none"))
    assert r.recovery_seconds == 0.0
    s = Scenario(duration=30, rate=40, capacity=60, timeout=1.0, outage_end=20,
                 phases=(Phase(0, 30, 1.0),))
    assert simulate(s, RetryPolicy("none")).recovery_seconds is None


def test_sample_scenarios_load_and_compare(data_dir):
    for name in ("outage.json", "hard_down.json"):
        s = load_scenario(data_dir / name)
        results = compare(s)
        assert [r.policy for r in results] == [p.name for p in s.policies]
        by = {r.policy: r for r in results}
        assert by["no-retry"].amplification == 1.0
        assert by["immediate-x4"].peak_load > s.capacity
        assert by["jitter+breaker"].attempts_sent < by["full-jitter-x4"].attempts_sent


def test_unknown_policy_name(small_scenario):
    with pytest.raises(KeyError):
        small_scenario.policy("missing")


def test_invalid_phase():
    with pytest.raises(ValueError):
        Phase(5, 5, 0.1)
    with pytest.raises(ValueError):
        Phase(0, 5, 0.1, mode="slow")
