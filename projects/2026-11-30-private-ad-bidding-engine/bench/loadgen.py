"""Open-loop HTTP load generator for POST /bid.

Requests are scheduled at a fixed rate (split across client processes) and latency is
measured from the *scheduled* send time, so a slow server cannot hide queueing delay by
slowing the client down (no coordinated omission). The run fails the SLO check if the
achieved rate falls short of the target or p99 exceeds --slo-p99-ms.

  python bench/loadgen.py --url http://localhost:8080 --qps 2000 --duration 30 --procs 2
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

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bidengine.catalog import generate_bid_request  # noqa: E402


def client(args, cid: int, start_at: float, q) -> None:
    import aiohttp

    rate = args.qps / args.procs
    n = int(rate * args.duration)
    rng = random.Random(500 + cid)
    bodies = [json.dumps(generate_bid_request(rng, cid * 10_000_000 + i)[1]).encode() for i in range(min(n, 20_000))]

    async def run():
        lat = np.full(n, np.nan)
        status_err = 0
        conn = aiohttp.TCPConnector(limit=args.connections, ttl_dns_cache=300)
        timeout = aiohttp.ClientTimeout(total=args.timeout)
        async with aiohttp.ClientSession(connector=conn, timeout=timeout,
                                         headers={"Content-Type": "application/json"}) as s:
            async def one(i: int, scheduled: float) -> None:
                nonlocal status_err
                try:
                    async with s.post(args.url + "/bid", data=bodies[i % len(bodies)]) as r:
                        await r.read()
                        if r.status != 200:
                            status_err += 1
                            return
                    lat[i] = time.perf_counter() - scheduled
                except (aiohttp.ClientError, asyncio.TimeoutError):
                    status_err += 1

            loop_start = time.perf_counter() + max(0.0, start_at - time.time())
            await asyncio.sleep(max(0.0, start_at - time.time()))
            tasks = []
            for i in range(n):
                scheduled = loop_start + i / rate
                delay = scheduled - time.perf_counter()
                if delay > 0:
                    await asyncio.sleep(delay)
                tasks.append(asyncio.create_task(one(i, scheduled)))
            await asyncio.gather(*tasks)
            end = time.perf_counter()
        q.put({"lat": lat.tolist(), "errors": status_err, "elapsed": end - loop_start, "n": n})

    asyncio.run(run())


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--qps", type=float, default=1000)
    p.add_argument("--duration", type=float, default=20)
    p.add_argument("--procs", type=int, default=2, help="client processes")
    p.add_argument("--connections", type=int, default=128, help="per client process")
    p.add_argument("--timeout", type=float, default=5.0)
    p.add_argument("--slo-p99-ms", type=float, default=35.0)
    args = p.parse_args()

    q = mp.Queue()
    start_at = time.time() + 2.0 + 0.2 * args.procs  # let clients pre-build bodies
    procs = [mp.Process(target=client, args=(args, i, start_at, q)) for i in range(args.procs)]
    for pr in procs:
        pr.start()
    res = [q.get() for _ in procs]
    for pr in procs:
        pr.join()
    lat = np.concatenate([np.array(r["lat"]) for r in res])
    ok = lat[~np.isnan(lat)] * 1000
    sent = sum(r["n"] for r in res)
    elapsed = max(r["elapsed"] for r in res)
    pct = {k: round(float(np.percentile(ok, v)), 2) if ok.size else None
           for k, v in (("p50", 50), ("p90", 90), ("p99", 99), ("p999", 99.9), ("max", 100))}
    achieved = ok.size / elapsed
    out = {
        "target_qps": args.qps, "achieved_qps": round(achieved, 1), "sent": sent,
        "ok": int(ok.size), "errors": sum(r["errors"] for r in res),
        "duration_s": round(elapsed, 2), "latency_ms": pct,
        "slo": {"p99_ms": args.slo_p99_ms,
                "met": bool(ok.size and pct["p99"] <= args.slo_p99_ms and achieved >= 0.98 * args.qps)},
        "client_procs": args.procs, "cpu_count": os.cpu_count(), "python": platform.python_version(),
    }
    print(json.dumps(out, indent=2))
    return 0 if out["slo"]["met"] else 1


if __name__ == "__main__":
    sys.exit(main())
