"""State stores. Redis in production; an in-memory twin with the same API for unit tests.

Keys (all values are pseudonymous or aggregate; no raw identifiers are ever stored):
  ctx:{context_key}          float32 bytes of a context embedding, TTL
  freq:{user_key}            hash campaign_id -> impressions served this epoch, TTL = epoch length
  spend:{yyyymmdd}           hash campaign_id -> spend today (currency units), TTL 2 days
  cstats:impressions|clicks  hash campaign_id -> running totals from the Flink aggregates
"""
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Iterable

import numpy as np


def day_key(now: float | None = None) -> str:
    return time.strftime("%Y%m%d", time.gmtime(time.time() if now is None else now))


class LocalLRU:
    def __init__(self, capacity: int = 50_000):
        self.capacity = capacity
        self._d: OrderedDict[str, np.ndarray] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, key: str) -> np.ndarray | None:
        v = self._d.get(key)
        if v is None:
            self.misses += 1
            return None
        self._d.move_to_end(key)
        self.hits += 1
        return v

    def put(self, key: str, value: np.ndarray) -> None:
        self._d[key] = value
        self._d.move_to_end(key)
        while len(self._d) > self.capacity:
            self._d.popitem(last=False)

    def __len__(self) -> int:
        return len(self._d)


class InMemoryStore:
    def __init__(self):
        self.vectors: dict[str, bytes] = {}
        self.freq: dict[str, dict[str, int]] = {}
        self.spend: dict[str, dict[str, float]] = {}
        self.impressions: dict[str, int] = {}
        self.clicks: dict[str, int] = {}

    async def get_vector(self, key: str) -> bytes | None:
        return self.vectors.get(key)

    async def set_vector(self, key: str, data: bytes, ttl: int) -> None:
        self.vectors[key] = data

    async def freq_counts(self, user_key: str, campaign_ids: Iterable[str]) -> dict[str, int]:
        row = self.freq.get(user_key, {})
        return {c: row.get(c, 0) for c in campaign_ids}

    async def record_win(self, user_key: str | None, campaign_id: str, price_cpm: float,
                         day: str, freq_ttl: int) -> None:
        if user_key:
            row = self.freq.setdefault(user_key, {})
            row[campaign_id] = row.get(campaign_id, 0) + 1
        d = self.spend.setdefault(day, {})
        d[campaign_id] = d.get(campaign_id, 0.0) + price_cpm / 1000.0

    async def spend_snapshot(self, day: str) -> dict[str, float]:
        return dict(self.spend.get(day, {}))

    async def add_campaign_stats(self, rows: Iterable[dict]) -> int:
        n = 0
        for r in rows:
            c = r["campaign_id"]
            self.impressions[c] = self.impressions.get(c, 0) + int(r.get("impressions") or 0)
            self.clicks[c] = self.clicks.get(c, 0) + int(r.get("clicks") or 0)
            n += 1
        return n

    async def campaign_stats(self) -> tuple[dict[str, int], dict[str, int]]:
        return dict(self.impressions), dict(self.clicks)

    async def close(self) -> None:
        pass


class RedisStore:
    def __init__(self, url: str = "redis://localhost:6379/0", max_connections: int = 64):
        import redis.asyncio as aioredis

        # Blocking pool: under bursts, wait briefly for a connection instead of failing.
        pool = aioredis.BlockingConnectionPool.from_url(url, max_connections=max_connections, timeout=2)
        self.r = aioredis.Redis(connection_pool=pool)

    async def ping(self) -> bool:
        return bool(await self.r.ping())

    async def get_vector(self, key: str) -> bytes | None:
        return await self.r.get(f"ctx:{key}")

    async def set_vector(self, key: str, data: bytes, ttl: int) -> None:
        await self.r.set(f"ctx:{key}", data, ex=ttl)

    async def freq_counts(self, user_key: str, campaign_ids: Iterable[str]) -> dict[str, int]:
        ids = list(campaign_ids)
        if not ids:
            return {}
        vals = await self.r.hmget(f"freq:{user_key}", ids)
        return {c: int(v) if v is not None else 0 for c, v in zip(ids, vals)}

    async def record_win(self, user_key: str | None, campaign_id: str, price_cpm: float,
                         day: str, freq_ttl: int) -> None:
        p = self.r.pipeline(transaction=False)
        if user_key:
            p.hincrby(f"freq:{user_key}", campaign_id, 1)
            p.expire(f"freq:{user_key}", freq_ttl)
        p.hincrbyfloat(f"spend:{day}", campaign_id, price_cpm / 1000.0)
        p.expire(f"spend:{day}", 2 * 86_400)
        await p.execute()

    async def spend_snapshot(self, day: str) -> dict[str, float]:
        raw = await self.r.hgetall(f"spend:{day}")
        return {k.decode(): float(v) for k, v in raw.items()}

    async def add_campaign_stats(self, rows: Iterable[dict]) -> int:
        p = self.r.pipeline(transaction=False)
        n = 0
        for r in rows:
            c = r["campaign_id"]
            p.hincrby("cstats:impressions", c, int(r.get("impressions") or 0))
            p.hincrby("cstats:clicks", c, int(r.get("clicks") or 0))
            n += 1
        if n:
            await p.execute()
        return n

    async def campaign_stats(self) -> tuple[dict[str, int], dict[str, int]]:
        p = self.r.pipeline(transaction=False)
        p.hgetall("cstats:impressions")
        p.hgetall("cstats:clicks")
        imp, clk = await p.execute()
        return ({k.decode(): int(v) for k, v in imp.items()},
                {k.decode(): int(v) for k, v in clk.items()})

    async def close(self) -> None:
        await self.r.aclose()
