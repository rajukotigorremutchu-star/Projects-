"""Closed-loop load generator with a zero-data-loss check.

    python bench/loadgen.py --protocol rest --target http://localhost:8080 --concurrency 10000 --duration 60
    python bench/loadgen.py --protocol grpc --target localhost:50051 --concurrency 10000 --duration 60

`--concurrency` is the number of requests kept in flight at once (one per virtual
client, each sending its next request as soon as the previous one returns), split
over `--procs` client processes. Every event has a unique id. A request that fails
or returns 503 is retried with the same id (idempotent), up to --retries times.

After the run the generator checks PostgreSQL:
  lost      = acknowledged by the server but not in the events table   (must be 0)
  unacked   = never acknowledged after all retries                     (reported)
  stored    = rows in the events table for this run (= acked + any whose ack was lost in flight)

--chaos-cmd runs a shell command --chaos-at seconds into the run (e.g. restart
PostgreSQL or SIGKILL the API) to test the guarantees under failure.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import multiprocessing as mp
import os
import random
import resource
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone

TENANTS = [f"tenant{i:02d}" for i in range(20)]
TYPES = ["order.created", "order.paid", "cart.updated", "page.viewed", "user.signed_up", "payment.failed"]


def make_event(event_id: str, rnd: random.Random) -> dict:
    return {
        "event_id": event_id,
        "tenant_id": rnd.choice(TENANTS),
        "event_type": rnd.choice(TYPES),
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "payload": {"user_id": f"u{rnd.randrange(50_000)}", "amount_cents": rnd.randrange(100, 50_000),
                    "sku": f"sku-{rnd.randrange(2_000)}"},
    }


class Stats:
    def __init__(self):
        self.lat: list[float] = []      # seconds, per successful event (incl. retries)
        self.acked: list[str] = []
        self.unacked: list[str] = []
        self.attempts = 0
        self.retries = 0
        self.status: dict[str, int] = {}
        self.inflight = 0
        self.max_inflight = 0
        self.first_ack: float | None = None
        self.last_ack: float = 0.0

    def note(self, key: str) -> None:
        self.status[key] = self.status.get(key, 0) + 1


async def run_rest(args, proc: int, conc: int, run_id: str, stats: Stats, stop_at: float) -> None:
    import aiohttp
    connector = aiohttp.TCPConnector(limit=0, ttl_dns_cache=300)
    timeout = aiohttp.ClientTimeout(total=args.timeout)
    url = args.target.rstrip("/") + "/v1/events"
    async with aiohttp.ClientSession(connector=connector, timeout=timeout,
                                     json_serialize=lambda o: json.dumps(o, separators=(",", ":"))) as session:
        async def send(event) -> str:
            async with session.post(url, json=event) as resp:
                await resp.read()
                if resp.status in (200, 201):
                    return "ok"
                return f"http_{resp.status}"
        await _drive(args, proc, conc, run_id, stats, stop_at, send)


async def run_grpc(args, proc: int, conc: int, run_id: str, stats: Stats, stop_at: float) -> None:
    import grpc
    from google.protobuf.timestamp_pb2 import Timestamp

    from eventplane.rpc import eventplane_pb2 as pb
    from eventplane.rpc import eventplane_pb2_grpc as pb_grpc
    channels = [grpc.aio.insecure_channel(args.target, options=[("grpc.use_local_subchannel_pool", 1)])
                for _ in range(args.channels)]
    stubs = [pb_grpc.IngestServiceStub(c) for c in channels]
    counter = 0

    async def send(event) -> str:
        nonlocal counter
        counter += 1
        ts = Timestamp()
        ts.FromDatetime(datetime.fromisoformat(event["occurred_at"]))
        msg = pb.Event(event_id=event["event_id"], tenant_id=event["tenant_id"], event_type=event["event_type"],
                       occurred_at=ts, payload_json=json.dumps(event["payload"]))
        try:
            r = await stubs[counter % len(stubs)].Publish(pb.PublishRequest(event=msg), timeout=args.timeout)
        except grpc.aio.AioRpcError as exc:
            return f"grpc_{exc.code().name}"
        if r.status in (pb.PublishResult.CREATED, pb.PublishResult.DUPLICATE):
            return "ok"
        return f"rejected_{r.error_field}"
    try:
        await _drive(args, proc, conc, run_id, stats, stop_at, send)
    finally:
        for c in channels:
            await c.close()


async def _drive(args, proc, conc, run_id, stats: Stats, stop_at: float, send) -> None:
    rnd = random.Random(proc)

    async def worker(w: int) -> None:
        await asyncio.sleep(rnd.random() * args.ramp)  # spread connection setup over the ramp
        i = 0
        while time.monotonic() < stop_at:
            event_id = f"{run_id}-{proc}-{w}-{i}"
            i += 1
            event = make_event(event_id, rnd)
            started = time.monotonic()
            ok = False
            for attempt in range(args.retries + 1):
                stats.attempts += 1
                if attempt:
                    stats.retries += 1
                stats.inflight += 1
                stats.max_inflight = max(stats.max_inflight, stats.inflight)
                try:
                    outcome = await send(event)
                except Exception as exc:  # connection reset, timeout, server down
                    outcome = type(exc).__name__
                finally:
                    stats.inflight -= 1
                stats.note(outcome)
                if outcome == "ok":
                    ok = True
                    break
                await asyncio.sleep(min(2.0, 0.1 * 2 ** attempt) * (0.5 + rnd.random()))
            now = time.monotonic()
            if ok:
                stats.lat.append(now - started)
                stats.acked.append(event_id)
                stats.first_ack = stats.first_ack or now
                stats.last_ack = now
            else:
                stats.unacked.append(event_id)

    await asyncio.gather(*(worker(w) for w in range(conc)))


def proc_main(args, proc: int, conc: int, run_id: str, start_at: float, out_path: str) -> None:
    import uvloop
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (hard, hard))
    stats = Stats()
    runner = run_rest if args.protocol == "rest" else run_grpc
    delay = start_at - time.time()
    if delay > 0:
        time.sleep(delay)
    stop_at = time.monotonic() + args.duration
    if args.protocol == "grpc":
        asyncio.run(runner(args, proc, conc, run_id, stats, stop_at))  # grpc.aio does not support uvloop
    else:
        uvloop.run(runner(args, proc, conc, run_id, stats, stop_at))
    with open(out_path, "w") as f:
        json.dump({"lat": stats.lat, "acked": stats.acked, "unacked": stats.unacked, "attempts": stats.attempts,
                   "retries": stats.retries, "status": stats.status, "max_inflight": stats.max_inflight,
                   "first_ack": stats.first_ack, "last_ack": stats.last_ack}, f)


def pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return float("nan")
    k = min(len(sorted_vals) - 1, int(round(p / 100 * (len(sorted_vals) - 1))))
    return sorted_vals[k]


def verify(dsn: str, run_id: str, acked: list[str]) -> dict:
    import psycopg
    with psycopg.connect(dsn) as con:
        con.execute("CREATE TEMP TABLE acked (event_id text PRIMARY KEY)")
        with con.cursor().copy("COPY acked (event_id) FROM STDIN") as cp:
            for eid in acked:
                cp.write_row((eid,))
        lost = con.execute(
            "SELECT count(*) FROM acked a LEFT JOIN events e USING (event_id) WHERE e.event_id IS NULL").fetchone()[0]
        stored = con.execute("SELECT count(*) FROM events WHERE event_id LIKE %s", (run_id + "-%",)).fetchone()[0]
    return {"lost": lost, "stored_for_run": stored}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--protocol", choices=["rest", "grpc"], default="rest")
    p.add_argument("--target", default="http://localhost:8080")
    p.add_argument("--concurrency", type=int, default=10_000)
    p.add_argument("--duration", type=float, default=60)
    p.add_argument("--procs", type=int, default=2)
    p.add_argument("--channels", type=int, default=16, help="gRPC channels per process")
    p.add_argument("--ramp", type=float, default=2.0, help="seconds over which clients start")
    p.add_argument("--timeout", type=float, default=60)
    p.add_argument("--retries", type=int, default=8)
    p.add_argument("--pg-dsn", default=os.environ.get("PG_DSN", "postgresql://ep:ep@localhost:5432/eventplane"))
    p.add_argument("--chaos-cmd")
    p.add_argument("--chaos-at", type=float, default=10)
    p.add_argument("--label", default="")
    p.add_argument("--out")
    args = p.parse_args()

    run_id = "r" + uuid.uuid4().hex[:10]
    tmpdir = f"/tmp/loadgen-{run_id}"
    os.makedirs(tmpdir)
    start_at = time.time() + 1.0
    per = [args.concurrency // args.procs + (1 if i < args.concurrency % args.procs else 0) for i in range(args.procs)]
    ctx = mp.get_context("spawn")
    procs = [ctx.Process(target=proc_main, args=(args, i, per[i], run_id, start_at, f"{tmpdir}/{i}.json"))
             for i in range(args.procs)]
    for pr in procs:
        pr.start()
    chaos = None
    if args.chaos_cmd:
        time.sleep(max(0.0, start_at + args.chaos_at - time.time()))
        print(f"[chaos] t={args.chaos_at}s: {args.chaos_cmd}", file=sys.stderr)
        chaos = subprocess.run(args.chaos_cmd, shell=True, capture_output=True, text=True)
    for pr in procs:
        pr.join()

    lat, acked, unacked, status = [], [], [], {}
    attempts = retries = max_inflight = 0
    first, last = [], []
    for i in range(args.procs):
        with open(f"{tmpdir}/{i}.json") as f:
            d = json.load(f)
        lat += d["lat"]; acked += d["acked"]; unacked += d["unacked"]
        attempts += d["attempts"]; retries += d["retries"]; max_inflight += d["max_inflight"]
        for k, v in d["status"].items():
            status[k] = status.get(k, 0) + v
        if d["first_ack"]:
            first.append(d["first_ack"]); last.append(d["last_ack"])
    lat.sort()
    wall = (max(last) - min(first)) if first else 0.0
    result = {
        "label": args.label, "run_id": run_id, "protocol": args.protocol, "target": args.target,
        "concurrency": args.concurrency, "client_procs": args.procs, "duration_s": args.duration,
        "max_inflight_observed": max_inflight,
        "acked_events": len(acked), "unacked_events": len(unacked),
        "attempts": attempts, "retries": retries, "outcomes": status,
        "throughput_eps": round(len(acked) / wall, 1) if wall else 0.0,
        "latency_ms": {k: round(1000 * pct(lat, q), 1) for k, q in
                       (("p50", 50), ("p90", 90), ("p99", 99), ("p999", 99.9), ("max", 100))},
        "chaos": {"cmd": args.chaos_cmd, "at_s": args.chaos_at,
                  "rc": chaos.returncode if chaos else None,
                  "output": (chaos.stderr or "").strip() if chaos else None} if args.chaos_cmd else None,
    }
    time.sleep(1.0)
    result.update(verify(args.pg_dsn, run_id, acked))
    result["zero_data_loss"] = result["lost"] == 0
    print(json.dumps(result, indent=2))
    if args.out:
        with open(args.out, "w") as f:
            json.dump(result, f, indent=2)
            f.write("\n")
    return 0 if result["lost"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
