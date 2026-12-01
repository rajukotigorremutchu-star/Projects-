"""MongoDB read model against a real MongoDB 7 (Testcontainers)."""
from datetime import datetime, timedelta, timezone

import pytest
from pymongo import MongoClient

from eventplane.readmodel import WINDOWS, AsyncReadModel, ensure_indexes, write_daily, write_windows

pytestmark = pytest.mark.docker
T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def win(minute, count, etype="order.created"):
    start = T0 + timedelta(minutes=minute)
    return {"tenant_id": "acme", "event_type": etype, "window_start": start,
            "window_end": start + timedelta(minutes=1), "count": count}


@pytest.fixture
def db(mongo_uri):
    with MongoClient(mongo_uri, tz_aware=True) as c:
        c.drop_database("ep_test")
        yield c["ep_test"]


def test_upserts_overwrite_instead_of_adding(db):
    ensure_indexes(db)
    write_windows(db, [win(0, 5), win(1, 2)], "stream")
    write_windows(db, [win(0, 7)], "stream")       # later micro-batch: full new value
    write_windows(db, [win(0, 7)], "stream")       # replayed micro-batch: same value again
    write_windows(db, [win(1, 3)], "batch")        # batch recompute wins
    docs = {d["window_start"]: d for d in db[WINDOWS].find()}
    assert docs[T0]["count"] == 7
    assert docs[T0 + timedelta(minutes=1)]["count"] == 3 and docs[T0 + timedelta(minutes=1)]["source"] == "batch"
    assert db[WINDOWS].count_documents({}) == 2


def test_naive_spark_timestamps_are_treated_as_utc(db):
    naive = win(0, 1)
    naive["window_start"] = naive["window_start"].replace(tzinfo=None)
    naive["window_end"] = naive["window_end"].replace(tzinfo=None)
    write_windows(db, [naive, win(0, 4)], "stream")
    assert db[WINDOWS].count_documents({}) == 1


async def test_async_reader_filters(db, mongo_uri):
    write_windows(db, [win(0, 1), win(1, 2), win(2, 3), win(1, 9, "order.paid")], "stream")
    write_daily(db, [{"tenant_id": "acme", "event_type": "order.created", "day": "2026-12-01", "events": 6,
                      "distinct_users": 4, "first_seen": T0, "last_seen": T0}])
    r = AsyncReadModel(mongo_uri, "ep_test")
    try:
        rows = await r.window_counts("acme", "order.created", T0 + timedelta(minutes=1), T0 + timedelta(minutes=3))
        assert [w["count"] for w in rows] == [2, 3]
        assert len(await r.window_counts("acme", None, None, None)) == 4
        assert (await r.daily("acme"))[0]["distinct_users"] == 4
    finally:
        await r.close()
