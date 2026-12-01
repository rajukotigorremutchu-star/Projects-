"""PostgreSQL store and outbox relay against a real PostgreSQL 16 (Testcontainers)."""
import asyncio
import json

import asyncpg
import pytest

from eventplane.exporter import SegmentExporter
from eventplane.models import parse_event
from eventplane.store import PgEventStore

from .conftest import NOW, make_event

pytestmark = pytest.mark.docker


@pytest.fixture
async def store(pg_dsn):
    s = await PgEventStore.connect(pg_dsn, 1, 4)
    async with s.pool.acquire() as con:
        await con.execute("TRUNCATE events, export_checkpoints")
    await s.create_tenant("acme", "Acme")
    yield s
    await s.close()


def ev(i, **over):
    return parse_event(make_event(i, **over), NOW)


async def test_insert_is_idempotent(store):
    assert await store.insert_batch([ev(1), ev(2), ev(1)]) == ["created", "created", "duplicate"]
    assert await store.insert_batch([ev(2), ev(3)]) == ["duplicate", "created"]
    assert await store.count_events() == 3
    got = await store.get_event("evt_00000001")
    assert got["payload"] == {"user_id": "u1"} and got["tenant_id"] == "acme"


async def test_concurrent_batches_with_overlapping_ids(store):
    batches = [[ev(i) for i in range(start, start + 200)] for start in range(0, 1000, 100)]  # each id twice
    results = await asyncio.gather(*(store.insert_batch(b) for b in batches))
    flat = [s for r in results for s in r]
    assert len(flat) == 2000 and flat.count("created") == 1100  # ids 0..1099, each created exactly once
    assert await store.count_events() == 1100


async def test_foreign_key_protects_unknown_tenants(store):
    assert not await store.tenant_exists("ghost")
    with pytest.raises(asyncpg.ForeignKeyViolationError):
        await store.insert_batch([ev(1, tenant_id="ghost")])
    assert await store.count_events() == 0


def read_segments(root):
    rows = []
    for f in sorted((root / "events").glob("*.jsonl")):
        rows += [json.loads(line) for line in f.read_text().splitlines()]
    return rows


async def test_exporter_writes_segments_and_checkpoints(store, tmp_path):
    await store.insert_batch([ev(i) for i in range(50)])
    exp = SegmentExporter(store.pool, tmp_path, batch_size=20)
    assert await exp.drain() == 50
    assert len(list((tmp_path / "events").glob("*.jsonl"))) == 3
    rows = read_segments(tmp_path)
    assert sorted(r["event_id"] for r in rows) == sorted(f"evt_{i:08d}" for i in range(50))
    assert rows[0]["payload"] == {"user_id": "u0"}  # nested JSON, not a string
    assert await exp.export_once() == 0  # caught up
    await store.insert_batch([ev(99)])
    assert await exp.drain() == 1
    _, _, exported = await exp.checkpoint()
    assert exported == 51


async def test_exporter_never_skips_a_slow_transaction(store, tmp_path, pg_dsn):
    """A transaction that inserts first (lower seq) but commits last must still be exported."""
    exp = SegmentExporter(store.pool, tmp_path)
    slow = await asyncpg.connect(pg_dsn)
    tx = slow.transaction()
    await tx.start()
    await slow.execute("INSERT INTO events (event_id, tenant_id, event_type, occurred_at, payload) "
                       "VALUES ('evt_slow_0001', 'acme', 'order.created', now(), '{}')")
    await store.insert_batch([ev(1), ev(2)])  # commits while the slow one is open
    await exp.drain()
    exported = {r["event_id"] for r in read_segments(tmp_path)}
    # Rows from the fast transaction have a higher txid than the open one, so they wait too.
    assert "evt_slow_0001" not in exported
    await tx.commit()
    await slow.close()
    await exp.drain()
    exported = [r["event_id"] for r in read_segments(tmp_path)]
    assert sorted(exported) == ["evt_00000001", "evt_00000002", "evt_slow_0001"]


async def test_crash_before_checkpoint_reexports_without_loss(store, tmp_path):
    await store.insert_batch([ev(i) for i in range(10)])
    exp = SegmentExporter(store.pool, tmp_path, batch_size=10)
    await exp.export_once()
    await store.pool.execute("DELETE FROM export_checkpoints")  # simulate: segment renamed, checkpoint lost
    await store.insert_batch([ev(i) for i in range(10, 15)])
    exp.batch_size = 100
    await exp.drain()
    rows = read_segments(tmp_path)
    assert len(rows) == 25  # first 10 delivered twice ...
    assert len({r["event_id"] for r in rows}) == 15  # ... and dedupe on event_id gives exactly 15
    assert len(list((tmp_path / "events").glob("*.jsonl"))) == 2  # second file has a different name
