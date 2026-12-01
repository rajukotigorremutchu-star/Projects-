"""Relational system of record (PostgreSQL) and an in-memory twin for unit tests."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any, Sequence

import orjson

from .models import Event

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id   text PRIMARY KEY,
    name        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS events (
    event_id     text PRIMARY KEY,                      -- idempotency key
    seq          bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
    tenant_id    text NOT NULL REFERENCES tenants (tenant_id),
    event_type   text NOT NULL,
    occurred_at  timestamptz NOT NULL,
    received_at  timestamptz NOT NULL DEFAULT now(),
    txid         xid8 NOT NULL DEFAULT pg_current_xact_id(),  -- for gap-free outbox export
    payload      jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS events_txid_seq ON events (txid, seq);
CREATE INDEX IF NOT EXISTS events_tenant_type_time ON events (tenant_id, event_type, occurred_at);

CREATE TABLE IF NOT EXISTS export_checkpoints (
    name        text PRIMARY KEY,
    last_txid   xid8 NOT NULL,
    last_seq    bigint NOT NULL,
    exported    bigint NOT NULL DEFAULT 0,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
"""

INSERT_SQL = """
INSERT INTO events (event_id, tenant_id, event_type, occurred_at, payload)
SELECT u.event_id, u.tenant_id, u.event_type, u.occurred_at, u.payload::jsonb
FROM unnest($1::text[], $2::text[], $3::text[], $4::timestamptz[], $5::text[])
     AS u(event_id, tenant_id, event_type, occurred_at, payload)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""


def statuses_for(events: Sequence[Event], inserted: set[str]) -> list[str]:
    """'created' for the first occurrence of each inserted id, 'duplicate' otherwise."""
    out = []
    for e in events:
        if e.event_id in inserted:
            out.append("created")
            inserted.discard(e.event_id)
        else:
            out.append("duplicate")
    return out


class InMemoryEventStore:
    """Same interface as PgEventStore, no durability. For unit tests."""

    def __init__(self, tenants: Sequence[str] = ()):
        self.tenants: dict[str, str] = {t: t for t in tenants}
        self.events: dict[str, dict[str, Any]] = {}
        self._seq = 0
        self.fail_next: Exception | None = None
        self.insert_calls = 0

    async def close(self) -> None:
        pass

    async def create_tenant(self, tenant_id: str, name: str) -> bool:
        if tenant_id in self.tenants:
            return False
        self.tenants[tenant_id] = name
        return True

    async def tenant_exists(self, tenant_id: str) -> bool:
        return tenant_id in self.tenants

    async def insert_batch(self, events: Sequence[Event]) -> list[str]:
        self.insert_calls += 1
        await asyncio.sleep(0)
        if self.fail_next is not None:
            exc, self.fail_next = self.fail_next, None
            raise exc
        inserted = set()
        for e in events:
            if e.event_id not in self.events:
                self._seq += 1
                self.events[e.event_id] = {**e.to_dict(), "seq": self._seq, "received_at": datetime.now().astimezone().isoformat()}
                inserted.add(e.event_id)
        return statuses_for(events, inserted)

    async def get_event(self, event_id: str) -> dict[str, Any] | None:
        return self.events.get(event_id)

    async def count_events(self) -> int:
        return len(self.events)


class PgEventStore:
    """asyncpg-backed store. Writes are a single multi-row INSERT per batch."""

    def __init__(self, pool):
        self.pool = pool
        self._tenants: set[str] = set()
        self._missing: dict[str, float] = {}  # negative cache: tenant -> expiry

    @classmethod
    async def connect(cls, dsn: str, min_size: int = 2, max_size: int = 8) -> "PgEventStore":
        import asyncpg
        pool = await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)
        store = cls(pool)
        await store.init_schema()
        await store.refresh_tenants()
        return store

    async def close(self) -> None:
        await self.pool.close()

    async def init_schema(self) -> None:
        async with self.pool.acquire() as con:
            # Several workers may start at once; serialize DDL with an advisory lock.
            async with con.transaction():
                await con.execute("SELECT pg_advisory_xact_lock(4242)")
                await con.execute(SCHEMA_SQL)

    async def refresh_tenants(self) -> None:
        rows = await self.pool.fetch("SELECT tenant_id FROM tenants")
        self._tenants = {r["tenant_id"] for r in rows}

    async def create_tenant(self, tenant_id: str, name: str) -> bool:
        status = await self.pool.execute(
            "INSERT INTO tenants (tenant_id, name) VALUES ($1, $2) ON CONFLICT DO NOTHING", tenant_id, name)
        self._tenants.add(tenant_id)
        self._missing.pop(tenant_id, None)
        return status.endswith(" 1")

    async def tenant_exists(self, tenant_id: str) -> bool:
        if tenant_id in self._tenants:
            return True
        now = time.monotonic()
        if self._missing.get(tenant_id, 0) > now:
            return False
        found = await self.pool.fetchval("SELECT 1 FROM tenants WHERE tenant_id = $1", tenant_id)
        if found:
            self._tenants.add(tenant_id)
            return True
        self._missing[tenant_id] = now + 5.0
        return False

    async def insert_batch(self, events: Sequence[Event]) -> list[str]:
        cols = ([e.event_id for e in events], [e.tenant_id for e in events],
                [e.event_type for e in events], [e.occurred_at for e in events],
                [e.payload_json for e in events])
        rows = await self.pool.fetch(INSERT_SQL, *cols)
        return statuses_for(events, {r["event_id"] for r in rows})

    async def get_event(self, event_id: str) -> dict[str, Any] | None:
        row = await self.pool.fetchrow(
            "SELECT event_id, tenant_id, event_type, occurred_at, received_at, seq, payload::text AS payload "
            "FROM events WHERE event_id = $1", event_id)
        if row is None:
            return None
        return {
            "event_id": row["event_id"], "tenant_id": row["tenant_id"], "event_type": row["event_type"],
            "occurred_at": row["occurred_at"].isoformat(), "received_at": row["received_at"].isoformat(),
            "seq": row["seq"], "payload": orjson.loads(row["payload"]),
        }

    async def count_events(self) -> int:
        return await self.pool.fetchval("SELECT count(*) FROM events")
