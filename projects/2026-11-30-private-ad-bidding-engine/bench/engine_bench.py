"""In-process matching benchmark (no HTTP): sanitise + embed/cache + search + auction.

Runs P independent engine processes (one per core) on pre-generated requests and reports
aggregate throughput and per-request latency percentiles.

  python bench/engine_bench.py --procs 4 --requests 20000 --store memory
  python bench/engine_bench.py --procs 4 --requests 20000 --store redis --redis redis://localhost:6379/1
"""
from __future__ import annotations

import argparse
import asyncio
import json
import multiprocessing as mp
import os
import platform
import random
import sys
import time

# One BLAS thread per process: with N engine processes on N cores, multi-threaded BLAS
# oversubscribes the CPU and destroys tail latency.
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_v, "1")

import numpy as np  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from bidengine.catalog import generate_bid_request, generate_catalog  # noqa: E402
from bidengine.engine import BidEngine  # noqa: E402
from bidengine.events import NullSink  # noqa: E402
from bidengine.store import InMemoryStore, RedisStore  # noqa: E402


def worker(args, wid: int, q) -> None:
    async def run():
        store = RedisStore(args.redis) if args.store == "redis" else InMemoryStore()
        eng = BidEngine(generate_catalog(args.ads), store, NullSink(), b"bench-secret-0123456789abcdef")
        rng = random.Random(1000 + wid)
        reqs = [generate_bid_request(rng, i, n_contexts=args.contexts)[1] for i in range(args.requests + args.warmup)]
        for r in reqs[:args.warmup]:
            await eng.bid(r)
        await eng.drain()
        lat = np.empty(args.requests)
        t0 = time.perf_counter()
        for i, r in enumerate(reqs[args.warmup:]):
            t = time.perf_counter()
            await eng.bid(r)
            lat[i] = time.perf_counter() - t
        await eng.drain()
        wall = time.perf_counter() - t0
        await store.close()
        q.put((lat * 1000).tolist() + [wall])
    asyncio.run(run())


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--procs", type=int, default=os.cpu_count() or 1)
    p.add_argument("--requests", type=int, default=20_000, help="per process")
    p.add_argument("--warmup", type=int, default=5_000)
    p.add_argument("--ads", type=int, default=2_000)
    p.add_argument("--contexts", type=int, default=5_000, help="distinct pages in the traffic")
    p.add_argument("--store", choices=["memory", "redis"], default="memory")
    p.add_argument("--redis", default="redis://localhost:6379/1")
    args = p.parse_args()

    q = mp.Queue()
    procs = [mp.Process(target=worker, args=(args, i, q)) for i in range(args.procs)]
    for pr in procs:
        pr.start()
    results = [q.get() for _ in procs]
    for pr in procs:
        pr.join()
    walls = [r[-1] for r in results]
    lat = np.concatenate([np.array(r[:-1]) for r in results])
    total = args.requests * args.procs
    out = {
        "mode": "in-process engine (no HTTP)",
        "store": args.store, "procs": args.procs, "ads": args.ads, "requests": total,
        "throughput_qps": round(total / max(walls), 1),
        "latency_ms": {k: round(float(np.percentile(lat, q_)), 3)
                       for k, q_ in (("p50", 50), ("p90", 90), ("p99", 99), ("p999", 99.9))},
        "cpu": platform.processor() or platform.machine(), "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
