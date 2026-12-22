"""Deterministic discrete-event simulation of clients retrying against a backend.

Model
-----
* Requests arrive as a Poisson process at ``rate`` per second for
  ``duration`` seconds. Arrival times come from their own seeded RNG, so every
  policy in a comparison sees exactly the same arrivals.
* The backend's behaviour over time is a list of phases. Each phase has a base
  failure probability, a latency for normal responses and a failure ``mode``:
  ``error`` fails fast (after ``latency``) and ``timeout`` makes the client
  wait ``backend.timeout`` seconds before it sees the failure.
* The backend has a ``capacity`` in attempts per second. When the attempts
  started in the current one-second bucket exceed it, the excess share fails
  (probability ``1 - capacity / load`` on top of the phase failure rate) and
  those failures take ``timeout`` seconds, the way a saturated server queues
  and then drops work. This is what lets retries make an outage worse.
* All clients share one retry budget and one circuit breaker, as if they were
  a single client library instance in front of the backend.
"""

from __future__ import annotations

import heapq
import json
import math
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .breaker import BreakerConfig, CircuitBreaker
from .policies import RetryBudget, RetryPolicy


@dataclass(frozen=True)
class Phase:
    start: float
    end: float
    fail: float
    latency: float = 0.05
    mode: str = "error"

    def __post_init__(self):
        if self.end <= self.start:
            raise ValueError("phase end must be after start")
        if not 0 <= self.fail <= 1:
            raise ValueError("phase fail must be in [0, 1]")
        if self.mode not in ("error", "timeout"):
            raise ValueError("phase mode must be 'error' or 'timeout'")


@dataclass(frozen=True)
class Scenario:
    duration: float
    rate: float
    capacity: float
    timeout: float
    phases: tuple[Phase, ...]
    seed: int = 7
    outage_end: float | None = None
    breaker: BreakerConfig = field(default_factory=BreakerConfig)
    policies: tuple[RetryPolicy, ...] = ()

    def phase_at(self, t: float) -> Phase:
        for p in self.phases:
            if p.start <= t < p.end:
                return p
        return self.phases[-1] if t >= self.phases[-1].end else self.phases[0]

    def policy(self, name: str) -> RetryPolicy:
        for p in self.policies:
            if p.name == name:
                return p
        raise KeyError(f"no policy named {name!r}; have {[p.name for p in self.policies]}")


def load_scenario(path: str | Path) -> Scenario:
    d = json.loads(Path(path).read_text())
    b = d["backend"]
    phases = tuple(sorted((Phase(**p) for p in b["phases"]), key=lambda p: p.start))
    return Scenario(
        duration=float(d["duration"]),
        rate=float(d["rate"]),
        capacity=float(b["capacity"]),
        timeout=float(b["timeout"]),
        phases=phases,
        seed=int(d.get("seed", 7)),
        outage_end=b.get("outage_end"),
        breaker=BreakerConfig(**d.get("breaker", {})),
        policies=tuple(RetryPolicy.from_dict(p) for p in d.get("policies", [])),
    )


@dataclass
class SimResult:
    policy: str
    requests: int
    succeeded: int
    attempts_sent: int
    breaker_rejections: int
    budget_denials: int
    failures_by_reason: dict[str, int]
    peak_load: int
    overload_seconds: int
    latency_p50: float | None
    latency_p99: float | None
    recovery_seconds: float | None
    breaker_trips: int
    load_by_second: list[int] = field(repr=False)
    success_by_second: list[float | None] = field(repr=False)

    @property
    def success_rate(self) -> float:
        return self.succeeded / self.requests if self.requests else 0.0

    @property
    def amplification(self) -> float:
        return self.attempts_sent / self.requests if self.requests else 0.0

    def summary(self) -> dict:
        d = asdict(self)
        del d["load_by_second"], d["success_by_second"]
        d["success_rate"] = round(self.success_rate, 4)
        d["amplification"] = round(self.amplification, 3)
        return d


def percentile(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile, q in [0, 100]."""
    if not values:
        return None
    s = sorted(values)
    k = max(1, math.ceil(q / 100 * len(s)))
    return s[k - 1]


def arrivals(scenario: Scenario) -> list[float]:
    rng = random.Random(scenario.seed)
    out, t = [], 0.0
    while True:
        t += rng.expovariate(scenario.rate)
        if t >= scenario.duration:
            return out
        out.append(t)


def _recovery(success_by_second: list[float | None], outage_end: float | None,
              target: float = 0.95, hold: int = 5) -> float | None:
    """Seconds after ``outage_end`` until ``hold`` consecutive seconds of
    request success rate >= ``target`` (by arrival second)."""
    if outage_end is None:
        return None
    start = math.ceil(outage_end)
    for s in range(start, len(success_by_second) - hold + 1):
        window = success_by_second[s:s + hold]
        if all(v is not None and v >= target for v in window):
            return float(s - outage_end)
    return None


def simulate(scenario: Scenario, policy: RetryPolicy) -> SimResult:
    backend_rng = random.Random(scenario.seed + 1)
    jitter_rng = random.Random(scenario.seed + 2)
    breaker = CircuitBreaker(scenario.breaker) if policy.use_breaker else None
    budget = RetryBudget(policy.budget_ratio) if policy.budget_ratio is not None else None

    arr = arrivals(scenario)
    n = len(arr)
    attempts = [0] * n
    last_delay = [0.0] * n
    outcome: list[str | None] = [None] * n  # "ok" or a failure reason
    latency = [0.0] * n

    load: dict[int, int] = {}
    counters = {"sent": 0, "breaker": 0, "budget": 0}
    heap: list[tuple[float, int, str, int, bool]] = []
    seq = 0

    def push(t, kind, rid, ok=False):
        nonlocal seq
        heapq.heappush(heap, (t, seq, kind, rid, ok))
        seq += 1

    for rid, t in enumerate(arr):
        push(t, "attempt", rid)

    while heap:
        t, _, kind, rid, ok = heapq.heappop(heap)
        if kind == "attempt":
            is_retry = attempts[rid] > 0
            if breaker is not None and not breaker.allow(t):
                counters["breaker"] += 1
                outcome[rid] = "breaker_open"
                continue
            if is_retry and budget is not None and not budget.try_spend():
                counters["budget"] += 1
                outcome[rid] = "budget_exhausted"
                continue
            if not is_retry and budget is not None:
                budget.on_first_attempt()
            attempts[rid] += 1
            counters["sent"] += 1
            bucket = int(t)
            load[bucket] = load.get(bucket, 0) + 1
            phase = scenario.phase_at(t)
            fail_p = phase.fail
            overloaded = load[bucket] > scenario.capacity
            if overloaded:
                fail_p = 1 - (1 - fail_p) * (scenario.capacity / load[bucket])
            success = backend_rng.random() >= fail_p
            if success:
                lat = phase.latency
            elif overloaded or phase.mode == "timeout":
                lat = scenario.timeout
            else:
                lat = phase.latency
            push(t + lat, "complete", rid, success)
        else:  # complete
            if breaker is not None:
                breaker.record(t, ok)
            start = arr[rid]
            if ok:
                outcome[rid] = "ok"
                latency[rid] = t - start
                continue
            if attempts[rid] >= policy.max_attempts:
                outcome[rid] = "attempts_exhausted"
                continue
            d = policy.delay(attempts[rid], last_delay[rid], jitter_rng)
            last_delay[rid] = d
            if t + d > start + policy.deadline:
                outcome[rid] = "deadline"
                continue
            push(t + d, "attempt", rid)

    seconds = int(math.ceil(scenario.duration))
    load_series = [load.get(s, 0) for s in range(seconds + int(scenario.timeout * policy.max_attempts) + 1)]
    while len(load_series) > seconds and load_series[-1] == 0:
        load_series.pop()
    per_sec_total = [0] * seconds
    per_sec_ok = [0] * seconds
    for rid, t in enumerate(arr):
        s = int(t)
        per_sec_total[s] += 1
        per_sec_ok[s] += outcome[rid] == "ok"
    success_series = [ok / tot if tot else None for ok, tot in zip(per_sec_ok, per_sec_total)]

    reasons: dict[str, int] = {}
    for o in outcome:
        if o != "ok":
            reasons[o] = reasons.get(o, 0) + 1
    ok_lat = [latency[i] for i in range(n) if outcome[i] == "ok"]
    p50, p99 = percentile(ok_lat, 50), percentile(ok_lat, 99)
    trips = sum(1 for _, _, new in breaker.transitions if new == "open") if breaker else 0
    return SimResult(
        policy=policy.name,
        requests=n,
        succeeded=n - sum(reasons.values()),
        attempts_sent=counters["sent"],
        breaker_rejections=counters["breaker"],
        budget_denials=counters["budget"],
        failures_by_reason=dict(sorted(reasons.items())),
        peak_load=max(load_series, default=0),
        overload_seconds=sum(1 for x in load_series if x > scenario.capacity),
        latency_p50=None if p50 is None else round(p50, 4),
        latency_p99=None if p99 is None else round(p99, 4),
        recovery_seconds=_recovery(success_series, scenario.outage_end),
        breaker_trips=trips,
        load_by_second=load_series,
        success_by_second=success_series,
    )


def compare(scenario: Scenario, names: list[str] | None = None) -> list[SimResult]:
    pols = scenario.policies if not names else tuple(scenario.policy(n) for n in names)
    return [simulate(scenario, p) for p in pols]
