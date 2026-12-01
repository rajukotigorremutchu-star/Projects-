import asyncio

import pytest

from eventplane.batcher import GroupCommitBatcher, Overloaded
from eventplane.models import parse_event
from eventplane.store import InMemoryEventStore

from .conftest import NOW, make_event


def ev(i):
    return parse_event(make_event(i), NOW)


async def test_concurrent_requests_share_commits():
    store = InMemoryEventStore(["acme"])
    b = GroupCommitBatcher(store.insert_batch, max_events=500, max_wait_ms=5, max_inflight=1)
    await b.start()
    results = await asyncio.gather(*(b.submit([ev(i)]) for i in range(1000)))
    await b.close()
    assert all(r == ["created"] for r in results)
    assert len(store.events) == 1000
    assert store.insert_calls <= 4  # 1000 events in a handful of INSERTs, not 1000
    assert b.stats.max_batch <= 500


async def test_failed_commit_fails_every_waiter_and_nothing_is_acked():
    store = InMemoryEventStore(["acme"])
    store.fail_next = ConnectionError("db down")
    b = GroupCommitBatcher(store.insert_batch, max_events=100, max_wait_ms=20, max_inflight=1)
    await b.start()
    results = await asyncio.gather(*(b.submit([ev(i)]) for i in range(10)), return_exceptions=True)
    assert all(isinstance(r, ConnectionError) for r in results)
    assert store.events == {}
    # the retry (same ids) succeeds: idempotent
    results = await asyncio.gather(*(b.submit([ev(i)]) for i in range(10)))
    await b.close()
    assert results == [["created"]] * 10 and len(store.events) == 10


async def test_duplicates_inside_one_batch():
    store = InMemoryEventStore(["acme"])
    b = GroupCommitBatcher(store.insert_batch, max_wait_ms=20)
    await b.start()
    r1, r2 = await asyncio.gather(b.submit([ev(1)]), b.submit([ev(1)]))
    await b.close()
    assert sorted([r1[0], r2[0]]) == ["created", "duplicate"]


async def test_backpressure_rejects_instead_of_queueing_unbounded():
    gate = asyncio.Event()

    async def slow_sink(events):
        await gate.wait()
        return ["created"] * len(events)

    b = GroupCommitBatcher(slow_sink, max_events=10, max_wait_ms=0, max_inflight=1, max_queued=25)
    await b.start()
    pending = [asyncio.create_task(b.submit([ev(i)])) for i in range(30)]
    await asyncio.sleep(0.05)
    rejected = [t for t in pending if t.done() and isinstance(t.exception(), Overloaded)]
    assert rejected, "some submits should be refused with Overloaded"
    gate.set()
    await asyncio.gather(*pending, return_exceptions=True)
    await b.close()
    assert b.stats.rejected_overload == len(rejected)


async def test_close_flushes_queued_events():
    store = InMemoryEventStore(["acme"])
    b = GroupCommitBatcher(store.insert_batch, max_events=10_000, max_wait_ms=10_000)
    await b.start()
    t = asyncio.create_task(b.submit([ev(1), ev(2)]))
    await asyncio.sleep(0.01)
    await b.close()
    assert await t == ["created", "created"]


async def test_large_request_is_not_split_across_batches():
    store = InMemoryEventStore(["acme"])
    b = GroupCommitBatcher(store.insert_batch, max_events=5, max_wait_ms=1)
    await b.start()
    r = await b.submit([ev(i) for i in range(12)])  # bigger than max_events: one batch on its own
    await b.close()
    assert r == ["created"] * 12 and store.insert_calls == 1


@pytest.mark.parametrize("n", [0])
async def test_empty_submit(n):
    b = GroupCommitBatcher(InMemoryEventStore().insert_batch)
    assert await b.submit([]) == []
