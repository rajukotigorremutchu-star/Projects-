# retrysim — simulate retry policies and circuit breakers against an outage

## Problem

Retries turn a dependency's bad minute into more load on that same
dependency. "Retry 3 times" sounds harmless until every client does it during
an outage and the backend sees several times its normal traffic exactly when
it is weakest. Backoff, jitter, retry budgets and circuit breakers all exist to
limit that, but they trade it against success rate and latency, and it is hard
to reason about the trade without numbers.

`retrysim` runs a deterministic discrete-event simulation of a client
population calling a backend through an outage, once per retry policy, with
the same arrivals for every policy, and reports success rate, load
amplification, peak load against capacity, latency and recovery time. It can
also be used as a CI gate on a proposed client configuration.

## Architecture

```
retrysim/
  policies.py  RetryPolicy: max attempts, backoff (none, fixed, exponential,
               full jitter, decorrelated jitter), cap, per-request deadline,
               optional budget and breaker switches.
               RetryBudget: token bucket, each first attempt deposits `ratio`
               tokens, each retry spends one (gRPC/Finagle-style).
  breaker.py   CircuitBreaker over the last N completed calls: closed ->
               open when failure rate >= threshold (after min_calls), open ->
               half-open after open_seconds, half-open lets K probes through
               and closes only if all succeed. Clock passed in, transitions
               logged.
  simulate.py  Event loop on a heap of (time, seq) events: attempt and
               complete. Scenario = Poisson arrivals + backend phases
               (failure probability, latency, error/timeout mode) + capacity.
               Metrics: success rate, attempts per request, peak attempts/s,
               seconds over capacity, p50/p99 latency of successful requests,
               recovery time, breaker trips and rejections, budget denials.
  cli.py       compare (table or JSON, CI gates), run (one policy + ASCII
               load/success timeline).
data/
  outage.json     60 req/s, capacity 80/s, 15 s where 95% of calls hang to the
                  1 s timeout, 8 policies
  hard_down.json  same clients, 20 s where every call fails fast
```

Backend model, per attempt started at time `t`:

* the phase covering `t` gives a base failure probability and latency;
* if the attempts started in the current one-second bucket exceed
  `capacity`, the attempt fails with probability
  `1 - (1 - fail) * capacity / load`, and such failures take the full client
  timeout (a saturated server queues, then drops);
* `timeout`-mode failures also take the full timeout, `error`-mode failures
  return after the phase latency.

Arrivals, backend outcomes and jitter use three RNGs seeded from the
scenario, so runs are reproducible and every policy sees identical arrivals.

## Setup

```bash
cd projects/2026-12-22-retry-breaker-simulator
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 42 passed
```

## Usage

```bash
python -m retrysim compare data/outage.json
# policy                 success  amplif  peak overS    p50    p99  recov  brkRej  budDen
# no-retry                 83.4%    1.00    80     0   0.05   0.05      0       0       0
# immediate-x4             88.1%    1.45   237    16   0.05   3.05      0       0       0
# exponential-x4           89.7%    1.45   241    18   0.05   4.45      0       0       0
# full-jitter-x4           89.0%    1.45   240    17   0.05   3.82      0       0       0
# decorrelated-x4          90.1%    1.44   253    18   0.05   5.58      0       0       0
# jitter+budget10%         84.4%    1.03    81     2   0.05   0.14      0       0     854
# jitter+breaker           83.2%    0.86    80     0   0.05   0.12      1     919       0
# jitter+budget+breaker    83.2%    0.86    80     0   0.05   0.12      1     919       0

python -m retrysim run data/hard_down.json --policy jitter+breaker --bucket 10
#     t   load/s  success  load bar (| = capacity)
#     0     63.0   100.0%  ################################        |
#    20      1.5     0.0%  #                                       |
#    40     58.9    95.4%  #############################           |
#   ...

# CI gate: fail if any listed policy sends > 1.2 attempts per request
python -m retrysim compare data/outage.json --policy full-jitter-x4 --max-amplification 1.2
# ... GATE FAILED full-jitter-x4: amplification 1.45 > 1.2   (exit 1)
```

Columns: `amplif` attempts sent to the backend per request; `peak` the
highest attempts started in one second; `overS` seconds above capacity;
`p50`/`p99` end-to-end latency of successful requests in seconds; `recov`
seconds after `outage_end` until five straight seconds at >= 95% success;
`brkRej` attempts refused by the breaker; `budDen` retries refused by the
budget. Exit codes: 0 ok, 1 a gate failed, 2 bad input.

What the two sample scenarios show (and only for these parameters): every
unbounded retry policy roughly triples the peak load (about 240 attempts/s
against a capacity of 80) and keeps the backend over capacity for most of the
outage, while buying 5 to 7 points of success rate because the 95%-failure
outage still lets some retries through. Backoff shape barely moves the
totals here; it mostly moves p99 latency. A 10% retry budget or the breaker
keeps load at capacity, gives up most of that success gain, and the breaker
adds about a second of post-outage recovery while it probes.

## Design decisions

* **Same arrivals for every policy.** Arrivals have their own RNG, so
  differences between rows come from the policy, not from a different
  traffic sample.
* **Shared breaker and budget.** All simulated clients go through one
  breaker and one budget, which matches a single service instance with a
  client library. Per-client breakers would need a client-id dimension.
* **Breaker rejections are not retried.** A breaker-open error is a
  fast-fail signal; retrying it would only spin. It ends the request with
  reason `breaker_open`.
* **Budget checked per retry, at send time.** First attempts are never
  refused by the budget, so the budget bounds extra load without changing
  baseline behaviour.
* **Nearest-rank percentiles** so p99 is an observed latency, not an
  interpolated one.
* **Count-based breaker window** (last N calls) rather than a time window:
  simpler and deterministic; at a steady rate the two behave similarly.

## Limitations

* The overload model is memoryless: there is no queue that carries backlog
  from one second to the next. It shows load amplification, but it cannot
  reproduce metastable failures where a retry storm keeps the system down
  after the trigger is gone. In both sample scenarios, every policy recovers
  within about a second of the outage ending, which would not be true of
  many real systems.
* One backend, one client population, one-second capacity buckets. No
  per-host load balancing, connection pools, hedged requests or server-side
  load shedding.
* Arrivals are open-loop Poisson; real clients often slow down when calls
  are slow (closed-loop), which reduces amplification.
* The sample scenarios are synthetic. The numbers above describe this model
  with these parameters, not any real service; plug in your own rates,
  capacity and outage shape before drawing conclusions.
* `recovery_seconds` is measured by request arrival second with a fixed
  95% / 5 s rule.
