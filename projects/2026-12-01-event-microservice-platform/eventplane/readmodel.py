"""MongoDB read model: windowed counts and daily rollups written by the Spark jobs.

Documents are keyed deterministically (tenant|type|window), so re-running a job
overwrites rather than double-counts.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

WINDOWS = "window_counts"
DAILY = "daily_rollups"


def window_doc_id(tenant_id: str, event_type: str, window_start: datetime) -> str:
    return f"{tenant_id}|{event_type}|{_utc(window_start).strftime('%Y-%m-%dT%H:%M:%SZ')}"


def _utc(ts: datetime) -> datetime:
    return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)


def window_upserts(rows: Iterable[dict[str, Any]], source: str):
    """rows: dicts with tenant_id, event_type, window_start, window_end, count."""
    from pymongo import UpdateOne
    now = datetime.now(timezone.utc)
    ops = []
    for r in rows:
        ops.append(UpdateOne(
            {"_id": window_doc_id(r["tenant_id"], r["event_type"], r["window_start"])},
            {"$set": {"tenant_id": r["tenant_id"], "event_type": r["event_type"],
                      "window_start": _utc(r["window_start"]), "window_end": _utc(r["window_end"]),
                      "count": int(r["count"]), "source": source, "updated_at": now}},
            upsert=True))
    return ops


def daily_upserts(rows: Iterable[dict[str, Any]]):
    from pymongo import UpdateOne
    now = datetime.now(timezone.utc)
    ops = []
    for r in rows:
        day = str(r["day"])
        ops.append(UpdateOne(
            {"_id": f"{r['tenant_id']}|{r['event_type']}|{day}"},
            {"$set": {"tenant_id": r["tenant_id"], "event_type": r["event_type"], "day": day,
                      "events": int(r["events"]), "distinct_users": int(r["distinct_users"]),
                      "first_seen": _utc(r["first_seen"]), "last_seen": _utc(r["last_seen"]),
                      "updated_at": now}},
            upsert=True))
    return ops


def write_windows(db, rows: Iterable[dict[str, Any]], source: str) -> int:
    ops = window_upserts(rows, source)
    if ops:
        db[WINDOWS].bulk_write(ops, ordered=False)
    return len(ops)


def write_daily(db, rows: Iterable[dict[str, Any]]) -> int:
    ops = daily_upserts(rows)
    if ops:
        db[DAILY].bulk_write(ops, ordered=False)
    return len(ops)


def ensure_indexes(db) -> None:
    db[WINDOWS].create_index([("tenant_id", 1), ("event_type", 1), ("window_start", 1)])
    db[DAILY].create_index([("tenant_id", 1), ("day", 1)])


class AsyncReadModel:
    """Async reader used by the REST and gRPC query endpoints."""

    def __init__(self, uri: str, db_name: str):
        from pymongo import AsyncMongoClient
        self.client = AsyncMongoClient(uri, tz_aware=True)
        self.db = self.client[db_name]

    async def close(self) -> None:
        await self.client.close()

    async def window_counts(self, tenant_id: str, event_type: str | None,
                            start: datetime | None, end: datetime | None, limit: int = 1000) -> list[dict]:
        q: dict[str, Any] = {"tenant_id": tenant_id}
        if event_type:
            q["event_type"] = event_type
        rng = {}
        if start:
            rng["$gte"] = _utc(start)
        if end:
            rng["$lt"] = _utc(end)
        if rng:
            q["window_start"] = rng
        cur = self.db[WINDOWS].find(q, {"updated_at": 0}).sort("window_start", 1).limit(limit)
        return [d async for d in cur]

    async def daily(self, tenant_id: str) -> list[dict]:
        cur = self.db[DAILY].find({"tenant_id": tenant_id}, {"updated_at": 0}).sort("day", 1)
        return [d async for d in cur]


class InMemoryReadModel:
    def __init__(self, windows: list[dict] | None = None, daily: list[dict] | None = None):
        self.windows = windows or []
        self.daily_rows = daily or []

    async def close(self) -> None:
        pass

    async def window_counts(self, tenant_id, event_type, start, end, limit=1000):
        out = [w for w in self.windows if w["tenant_id"] == tenant_id
               and (not event_type or w["event_type"] == event_type)
               and (start is None or w["window_start"] >= start)
               and (end is None or w["window_start"] < end)]
        return sorted(out, key=lambda w: w["window_start"])[:limit]

    async def daily(self, tenant_id):
        return [d for d in self.daily_rows if d["tenant_id"] == tenant_id]
