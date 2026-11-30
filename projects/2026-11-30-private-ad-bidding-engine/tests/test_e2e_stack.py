"""End-to-end: the real docker-compose stack (Kafka, Flink SQL job, Redis, API, stats sink),
driven by Testcontainers' DockerCompose. Opt-in because it builds images and takes minutes:

    RUN_E2E=1 python -m pytest -q tests/test_e2e_stack.py
"""
import json
import os
import random
import time
import urllib.request
from pathlib import Path

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.skipif(os.environ.get("RUN_E2E") != "1", reason="set RUN_E2E=1")]

ROOT = Path(__file__).resolve().parents[1]
API = "http://localhost:8080"


def _get(url, timeout=3):
    with urllib.request.urlopen(url, timeout=timeout) as r:
        return json.loads(r.read())


def _post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def _wait(pred, timeout, what):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if pred():
                return
        except Exception:
            pass
        time.sleep(2)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture(scope="module")
def stack():
    from testcontainers.compose import DockerCompose

    compose = DockerCompose(str(ROOT), compose_file_name="docker-compose.yml", wait=False)
    compose.start()
    try:
        _wait(lambda: _get(API + "/healthz")["ok"], 300, "API")
        _wait(lambda: any(j["state"] == "RUNNING" for j in _get("http://localhost:8081/jobs/overview")["jobs"]),
              300, "Flink SQL job")
        yield compose
    finally:
        if os.environ.get("KEEP_STACK") != "1":
            compose.stop()


def test_events_flow_through_flink_into_redis_and_back_into_bidding(stack):
    import redis
    from confluent_kafka import Consumer

    from bidengine.catalog import generate_bid_request

    r = redis.Redis.from_url("redis://localhost:6379/0")
    r.delete("cstats:impressions", "cstats:clicks")
    rng = random.Random(42)
    sent = 0

    def drive_and_check():
        nonlocal sent
        for _ in range(100):  # keep traffic flowing so event-time windows close
            _, req = generate_bid_request(rng, sent)
            sent += 1
            resp = _post("/bid", req)
            if resp.get("fill"):
                _post("/events/impression", {"token": resp["token"]})
                if rng.random() < 0.1:
                    _post("/events/click", {"token": resp["token"]})
        return r.hlen("cstats:impressions") > 0

    _wait(drive_and_check, 240, "Flink campaign-stats to reach Redis")
    imp = {k.decode(): int(v) for k, v in r.hgetall("cstats:impressions").items()}
    assert sum(imp.values()) > 0 and all(k.startswith("cmp-") for k in imp)

    # The API folds the Flink aggregates back into its CTR estimates (pCTR leaves the 1% prior).
    def pctr_moved():
        for _ in range(50):
            _, req = generate_bid_request(rng, 10_000_000 + rng.randrange(10**6))
            resp = _post("/bid", req)
            if resp.get("fill") and resp["pctr"] != 0.01:
                return True
        return False
    _wait(pctr_moved, 60, "Flink-derived CTR to reach the auction")

    # Raw identifiers never reach the stream.
    c = Consumer({"bootstrap.servers": "localhost:29092", "group.id": f"e2e-{time.time()}",
                  "auto.offset.reset": "earliest"})
    c.subscribe(["ad-events"])
    msgs = []
    deadline = time.time() + 20
    while len(msgs) < 200 and time.time() < deadline:
        msgs += [m.value().decode() for m in c.consume(200, timeout=1) if not m.error()]
    c.close()
    blob = "\n".join(msgs)
    assert msgs and "@mail.example" not in blob and "203.0.113." not in blob and '"user-' not in blob
