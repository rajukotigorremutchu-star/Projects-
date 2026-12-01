"""Whole pipeline on real infrastructure:
REST + gRPC ingest -> PostgreSQL -> outbox relay -> Spark streaming -> MongoDB -> query APIs,
then the Spark batch job reconciles its count with PostgreSQL."""
import asyncio
from datetime import datetime, timezone

import asyncpg
import grpc
import pytest
from fastapi.testclient import TestClient
from google.protobuf.timestamp_pb2 import Timestamp
from pymongo import MongoClient

from eventplane.config import Settings
from eventplane.core import IngestCore
from eventplane.exporter import SegmentExporter
from eventplane.grpc_server import build_server
from eventplane.readmodel import WINDOWS, AsyncReadModel
from eventplane.rest_api import create_app
from eventplane.rpc import eventplane_pb2 as pb
from eventplane.rpc import eventplane_pb2_grpc as pb_grpc
from eventplane.store import PgEventStore

pytestmark = [pytest.mark.docker, pytest.mark.spark]
DB = "ep_e2e"


def test_end_to_end(pg_dsn, mongo_uri, spark, tmp_path):
    asyncio.run(_reset(pg_dsn))
    with MongoClient(mongo_uri) as c:
        c.drop_database(DB)
    settings = Settings(pg_dsn=pg_dsn, mongo_uri=mongo_uri, mongo_db=DB, batch_max_wait_ms=1)
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()

    # 1. REST ingest: 30 events in a batch + 1 duplicate + 1 invalid
    with TestClient(create_app(settings)) as client:
        assert client.post("/v1/tenants", json={"tenant_id": "acme"}).status_code == 201
        events = [{"event_id": f"e2e_rest_{i:04d}", "tenant_id": "acme",
                   "event_type": "order.created" if i % 3 else "order.paid",
                   "occurred_at": now, "payload": {"user_id": f"u{i % 7}"}} for i in range(30)]
        r = client.post("/v1/events/batch", json={"events": events + [events[0], {"event_id": "x"}]})
        assert r.json()["summary"] == {"created": 30, "duplicate": 1, "rejected": 1}

    # 2. gRPC ingest: 10 more
    asyncio.run(_grpc_publish(settings, now, 10))

    # 3. outbox relay -> landing segments
    landing = tmp_path / "landing"
    assert asyncio.run(_export(pg_dsn, landing)) == 40

    # 4. Spark streaming (one availableNow run) -> MongoDB
    from eventplane.spark_jobs.stream_aggregate import build_query, mongo_sink
    build_query(spark, str(landing), str(tmp_path / "ckpt"), mongo_sink(mongo_uri, DB), once=True).awaitTermination()
    with MongoClient(mongo_uri) as c:
        docs = list(c[DB][WINDOWS].find({"tenant_id": "acme"}))
    by_type = {}
    for d in docs:
        by_type[d["event_type"]] = by_type.get(d["event_type"], 0) + d["count"]
    assert by_type == {"order.created": 20 + 10, "order.paid": 10}

    # 5. query API reads the read model
    reader = AsyncReadModel(mongo_uri, DB)
    rows = asyncio.run(reader.window_counts("acme", "order.paid", None, None))
    assert sum(r["count"] for r in rows) == 10

    # 6. Spark batch: authoritative recompute + reconciliation with PostgreSQL
    from eventplane.spark_jobs.batch_aggregate import run
    report = run(spark, str(landing), str(tmp_path / "wh"), mongo_uri, DB, pg_dsn)
    assert report["reconciled"] and report["postgres_events"] == report["distinct_events"] == 40


async def _reset(dsn):
    store = await PgEventStore.connect(dsn, 1, 1)
    await store.pool.execute("TRUNCATE events, export_checkpoints")
    await store.close()


async def _export(dsn, landing):
    pool = await asyncpg.create_pool(dsn, min_size=1, max_size=1)
    try:
        return await SegmentExporter(pool, landing).drain()
    finally:
        await pool.close()


async def _grpc_publish(settings, now, n):
    store = await PgEventStore.connect(settings.pg_dsn, 1, 2)
    core = IngestCore(store, settings)
    await core.start()
    server, port = await build_server(core, store, None, "127.0.0.1:0")
    await server.start()
    ts = Timestamp()
    ts.FromDatetime(datetime.fromisoformat(now))
    async with grpc.aio.insecure_channel(f"127.0.0.1:{port}") as ch:
        stub = pb_grpc.IngestServiceStub(ch)
        r = await stub.PublishBatch(pb.PublishBatchRequest(events=[
            pb.Event(event_id=f"e2e_grpc_{i:04d}", tenant_id="acme", event_type="order.created",
                     occurred_at=ts, payload_json='{"user_id": "g1"}') for i in range(n)]))
    assert all(x.status == pb.PublishResult.CREATED for x in r.results)
    await server.stop(None)
    await core.close()
    await store.close()
