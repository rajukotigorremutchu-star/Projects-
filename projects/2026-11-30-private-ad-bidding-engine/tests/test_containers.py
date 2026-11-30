"""Integration tests against real Redis and Kafka, started with Testcontainers."""
import asyncio
import json
import time

import pytest

from conftest import bid_request, free_port

pytestmark = pytest.mark.docker

KAFKA_IMAGE = "apache/kafka:3.8.1"
REDIS_IMAGE = "redis:7-alpine"
SECRET = b"test-secret-0123456789abcdef0123"


@pytest.fixture(scope="module")
def redis_url():
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.waiting_utils import wait_for_logs

    c = DockerContainer(REDIS_IMAGE).with_exposed_ports(6379)
    c.start()
    try:
        wait_for_logs(c, "Ready to accept connections", timeout=60)
        yield f"redis://{c.get_container_host_ip()}:{c.get_exposed_port(6379)}/0"
    finally:
        c.stop()


@pytest.fixture(scope="module")
def kafka_bootstrap():
    """Single-node KRaft broker. The host port is fixed up front so it can be advertised."""
    from testcontainers.core.container import DockerContainer
    from testcontainers.core.waiting_utils import wait_for_logs

    port = free_port()
    c = (DockerContainer(KAFKA_IMAGE)
         .with_bind_ports(port, port)
         .with_envs(
             KAFKA_NODE_ID="1",
             KAFKA_PROCESS_ROLES="broker,controller",
             KAFKA_LISTENERS=f"EXTERNAL://:{port},CONTROLLER://:9093,INTERNAL://:9092",
             KAFKA_ADVERTISED_LISTENERS=f"EXTERNAL://localhost:{port},INTERNAL://localhost:9092",
             KAFKA_LISTENER_SECURITY_PROTOCOL_MAP="EXTERNAL:PLAINTEXT,CONTROLLER:PLAINTEXT,INTERNAL:PLAINTEXT",
             KAFKA_INTER_BROKER_LISTENER_NAME="INTERNAL",
             KAFKA_CONTROLLER_LISTENER_NAMES="CONTROLLER",
             KAFKA_CONTROLLER_QUORUM_VOTERS="1@localhost:9093",
             KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR="1",
             KAFKA_TRANSACTION_STATE_LOG_REPLICATION_FACTOR="1",
             KAFKA_TRANSACTION_STATE_LOG_MIN_ISR="1",
             KAFKA_GROUP_INITIAL_REBALANCE_DELAY_MS="0",
         ))
    c.start()
    try:
        wait_for_logs(c, "Kafka Server started", timeout=120)
        yield f"localhost:{port}"
    finally:
        c.stop()


def _store(url):
    from bidengine.store import RedisStore
    return RedisStore(url)


def test_redis_store_roundtrip(redis_url):
    import numpy as np

    async def go():
        s = _store(redis_url)
        await s.r.flushdb()
        v = np.arange(8, dtype=np.float32)
        await s.set_vector("k1", v.tobytes(), ttl=60)
        assert np.array_equal(np.frombuffer(await s.get_vector("k1"), dtype=np.float32), v)
        assert 0 < await s.r.ttl("ctx:k1") <= 60

        uk = "ab" * 16
        await s.record_win(uk, "c1", 2.5, "20261130", freq_ttl=3600)
        await s.record_win(uk, "c1", 1.5, "20261130", freq_ttl=3600)
        await s.record_win(None, "c2", 1.0, "20261130", freq_ttl=3600)
        assert await s.freq_counts(uk, ["c1", "c2"]) == {"c1": 2, "c2": 0}
        assert 0 < await s.r.ttl(f"freq:{uk}") <= 3600
        spend = await s.spend_snapshot("20261130")
        assert spend["c1"] == pytest.approx(0.004) and spend["c2"] == pytest.approx(0.001)

        await s.add_campaign_stats([{"campaign_id": "c1", "impressions": 10, "clicks": 1},
                                    {"campaign_id": "c1", "impressions": 5, "clicks": 0}])
        assert await s.campaign_stats() == ({"c1": 15}, {"c1": 1})
        await s.close()
    asyncio.run(go())


def test_engine_with_redis_cache_and_shared_state(redis_url, small_catalog):
    """Two engine instances (two API workers) share context cache, caps and spend via Redis."""
    from bidengine.engine import BidEngine
    from bidengine.events import MemorySink

    small_catalog[0].freq_cap = 1

    async def go():
        a = BidEngine(small_catalog, _store(redis_url), MemorySink(), SECRET)
        b = BidEngine(small_catalog, _store(redis_url), MemorySink(), SECRET)
        await a.store.r.flushdb()
        r1 = await a.bid(bid_request(i=1, user="dave"))
        await a.drain()
        r2 = await b.bid(bid_request(i=1, user="dave", request_id="req-2"))  # other worker, same page + user
        await b.drain()
        assert r1["ad"]["campaign_id"] == "c-run"
        assert r2["ad"]["campaign_id"] == "c-run2"          # cap enforced across workers
        assert b.counters["embed_calls"] == 0 and b.counters["redis_ctx_hits"] == 1
        keys = {k.decode() for k in await a.store.r.keys("*")}
        assert all(k.split(":")[0] in {"ctx", "freq", "spend"} for k in keys)
        assert not any("dave" in k for k in keys)
        await b.refresh()
        assert b.spend["c-run"] == pytest.approx(r1["price_cpm"] / 1000)
        await a.store.close()
        await b.store.close()
    asyncio.run(go())


def test_kafka_events_and_stats_sink(kafka_bootstrap, redis_url, small_catalog):
    from confluent_kafka import Consumer, Producer
    from confluent_kafka.admin import AdminClient, NewTopic

    from bidengine.engine import BidEngine
    from bidengine.events import ALLOWED_EVENT_FIELDS, EVENTS_TOPIC, STATS_TOPIC, KafkaSink, run_stats_sink

    admin = AdminClient({"bootstrap.servers": kafka_bootstrap})
    for f in admin.create_topics([NewTopic(EVENTS_TOPIC, 3, 1), NewTopic(STATS_TOPIC, 1, 1)]).values():
        f.result(timeout=30)

    async def produce():
        e = BidEngine(small_catalog, _store(redis_url), KafkaSink(kafka_bootstrap), SECRET)
        await e.store.r.flushdb()
        tokens = []
        for i in range(20):
            resp = await e.bid(bid_request(i=i, user=f"user-{i}"))
            tokens.append(resp["token"])
        for t in tokens[:5]:
            assert e.track("impression", t)
        assert e.track("click", tokens[0])
        await e.drain()
        assert e.sink.flush(10) == 0
        await e.store.close()
    asyncio.run(produce())

    c = Consumer({"bootstrap.servers": kafka_bootstrap, "group.id": "t", "auto.offset.reset": "earliest"})
    c.subscribe([EVENTS_TOPIC])
    events, deadline = [], time.time() + 30
    while len(events) < 26 and time.time() < deadline:
        for m in c.consume(100, timeout=1):
            if not m.error():
                events.append(json.loads(m.value()))
    c.close()
    assert sorted(e["type"] for e in events) == ["click"] + ["impression"] * 5 + ["win"] * 20
    raw = json.dumps(events)
    for leaked in ("198.51.100.23", "jane.doe@example.com", "user-1\"", "Mozilla", "+1 415"):
        assert leaked not in raw
    assert all(set(e) <= ALLOWED_EVENT_FIELDS for e in events)

    # Flink's output topic -> stats sink -> Redis
    p = Producer({"bootstrap.servers": kafka_bootstrap})
    for row in ({"campaign_id": "c-run", "impressions": 120, "clicks": 6, "wins": 130},
                {"campaign_id": "c-run", "impressions": 80, "clicks": 2, "wins": 90},
                {"bad": "row"}):
        p.produce(STATS_TOPIC, json.dumps(row).encode())
    p.produce(STATS_TOPIC, b"not json")
    p.flush(10)

    with asyncio.Runner() as runner:
        store = _store(redis_url)
        applied = run_stats_sink(kafka_bootstrap, store, runner.run, max_batches=15, poll_timeout=1.0)
        imp, clk = runner.run(store.campaign_stats())
        runner.run(store.close())
    assert applied == 2
    assert imp["c-run"] == 200 and clk["c-run"] == 8
