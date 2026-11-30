"""The bidding engine: sanitise -> context embedding (cached) -> vector search -> auction."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

import numpy as np

from .auction import CampaignStats, run_auction
from .catalog import Ad
from .embeddings import Embedder, HashingEmbedder, context_key
from .events import EventSink, make_event
from .index import AdIndex
from .privacy import InvalidRequest, Pseudonymizer, SanitizedRequest, sanitize_request
from .store import LocalLRU, day_key


@dataclass
class EngineConfig:
    top_k: int = 24
    min_relevance: float = 0.12
    context_ttl_s: int = 6 * 3600
    lru_capacity: int = 50_000
    prior_ctr: float = 0.01
    refresh_interval_s: float = 1.0
    emit_events: bool = True


class LatencyWindow:
    """Last-N latency samples (ms) for a cheap /metrics endpoint."""

    def __init__(self, size: int = 20_000):
        self.buf = np.zeros(size, dtype=np.float64)
        self.n = 0

    def add(self, ms: float) -> None:
        self.buf[self.n % len(self.buf)] = ms
        self.n += 1

    def percentiles(self) -> dict:
        k = min(self.n, len(self.buf))
        if k == 0:
            return {"count": 0}
        s = self.buf[:k]
        p50, p95, p99 = np.percentile(s, [50, 95, 99])
        return {"count": self.n, "p50_ms": round(float(p50), 3), "p95_ms": round(float(p95), 3), "p99_ms": round(float(p99), 3)}


class TokenSigner:
    """Signs the tracking token returned with a winning bid, so impression/click
    beacons cannot be forged or altered (e.g. to burn a competitor's budget)."""

    def __init__(self, secret: bytes):
        self._secret = secret

    def sign(self, payload: dict) -> str:
        body = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).rstrip(b"=")
        mac = hmac.new(self._secret, body, hashlib.sha256).digest()[:16]
        return body.decode() + "." + base64.urlsafe_b64encode(mac).rstrip(b"=").decode()

    def verify(self, token: str) -> dict | None:
        try:
            body, mac = token.split(".", 1)
            expected = hmac.new(self._secret, body.encode(), hashlib.sha256).digest()[:16]
            got = base64.urlsafe_b64decode(mac + "=" * (-len(mac) % 4))
            if not hmac.compare_digest(expected, got):
                return None
            return json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        except (ValueError, json.JSONDecodeError):
            return None


class BidEngine:
    def __init__(self, ads: list[Ad], store, sink: EventSink, secret: bytes,
                 embedder: Embedder | None = None, config: EngineConfig | None = None,
                 rotation_seconds: int = 86_400):
        self.config = config or EngineConfig()
        self.embedder = embedder or HashingEmbedder()
        self.index = AdIndex(ads, self.embedder)
        self.store = store
        self.sink = sink
        self.pseudo = Pseudonymizer(hashlib.sha256(b"pseudo:" + secret).digest(), rotation_seconds)
        self.signer = TokenSigner(hashlib.sha256(b"token:" + secret).digest())
        self.lru = LocalLRU(self.config.lru_capacity)
        self.budgets = {}
        for a in ads:
            self.budgets[a.campaign_id] = a.daily_budget
        self.stats: dict[str, CampaignStats] = {}
        self.spend: dict[str, float] = {}
        self.exhausted: frozenset[str] = frozenset()
        self._day = day_key()
        self.latency = LatencyWindow()
        self.counters = {"requests": 0, "fills": 0, "invalid": 0, "embed_calls": 0,
                         "redis_ctx_hits": 0, "store_write_errors": 0}
        self._pending: set[asyncio.Task] = set()
        self._is_async_embedder = not isinstance(self.embedder, HashingEmbedder)

    # ---- background work ------------------------------------------------------------
    def _spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._pending.add(task)
        task.add_done_callback(self._task_done)

    def _task_done(self, task: asyncio.Task) -> None:
        self._pending.discard(task)
        if not task.cancelled() and task.exception() is not None:
            self.counters["store_write_errors"] += 1

    async def drain(self) -> None:
        """Wait for in-flight background store writes (used on shutdown and in tests)."""
        while self._pending:
            await asyncio.gather(*list(self._pending), return_exceptions=True)

    async def refresh(self) -> None:
        """Pull Flink-derived CTR stats and today's spend (all workers) from the store."""
        self._day = day_key()
        imp, clk = await self.store.campaign_stats()
        self.stats = {c: CampaignStats(imp.get(c, 0), clk.get(c, 0)) for c in set(imp) | set(clk)}
        self.spend = await self.store.spend_snapshot(self._day)
        self._update_exhausted()

    def _update_exhausted(self) -> None:
        self.exhausted = frozenset(c for c, s in self.spend.items() if s >= self.budgets.get(c, float("inf")))

    async def refresh_forever(self) -> None:
        while True:
            try:
                await self.refresh()
            except Exception:  # keep bidding on stale state rather than crash
                pass
            await asyncio.sleep(self.config.refresh_interval_s)

    # ---- request path ---------------------------------------------------------------
    async def context_vector(self, req: SanitizedRequest) -> np.ndarray:
        key = context_key(self.embedder.name, req.page_url, req.page_text)
        vec = self.lru.get(key)
        if vec is not None:
            return vec
        raw = await self.store.get_vector(key)
        if raw is not None:
            vec = np.frombuffer(raw, dtype=np.float32)
            self.counters["redis_ctx_hits"] += 1
        else:
            text = f"{req.page_url.replace('/', ' ').replace('-', ' ')} {req.page_text}"
            self.counters["embed_calls"] += 1
            if self._is_async_embedder:
                vec = (await asyncio.to_thread(self.embedder.embed, [text]))[0]
            else:
                vec = self.embedder.embed([text])[0]
            vec = np.ascontiguousarray(vec, dtype=np.float32)
            self._spawn(self.store.set_vector(key, vec.tobytes(), self.config.context_ttl_s))
        self.lru.put(key, vec)
        return vec

    async def bid(self, raw: dict, now: float | None = None) -> dict:
        t0 = time.perf_counter()
        self.counters["requests"] += 1
        try:
            req = sanitize_request(raw, self.pseudo, now)
        except InvalidRequest as e:
            self.counters["invalid"] += 1
            return {"error": str(e)}
        vec = await self.context_vector(req)
        cands = self.index.search(vec, self.config.top_k, req.country, req.device_type,
                                  self.config.min_relevance, self.exhausted)
        freq = {}
        if req.user_key and cands:
            capped_camps = {c.ad.campaign_id for c in cands if c.ad.freq_cap}
            if capped_camps:
                freq = await self.store.freq_counts(req.user_key, capped_camps)
        result = run_auction(cands, req.floor_cpm, self.stats, freq, self.config.prior_ctr)
        resp: dict = {"request_id": req.request_id, "fill": result.winner is not None}
        if result.winner is None:
            resp["reason"] = result.reason
        else:
            w = result.winner
            ad = w.candidate.ad
            # Off the request path: the local spend below already guards this worker's budget.
            self._spawn(self.store.record_win(req.user_key, ad.campaign_id, result.price_cpm,
                                              self._day, self.pseudo.rotation_seconds))
            self.spend[ad.campaign_id] = self.spend.get(ad.campaign_id, 0.0) + result.price_cpm / 1000.0
            if self.spend[ad.campaign_id] >= self.budgets[ad.campaign_id]:
                self._update_exhausted()
            self.counters["fills"] += 1
            resp.update({
                "ad": {"ad_id": ad.ad_id, "campaign_id": ad.campaign_id,
                       "title": ad.title, "text": ad.text},
                "price_cpm": result.price_cpm,
                "relevance": round(w.candidate.relevance, 4),
                "pctr": round(w.pctr, 5),
                "token": self.signer.sign({"r": req.request_id, "c": ad.campaign_id, "a": ad.ad_id,
                                           "u": req.user_key, "s": req.segment}),
            })
            if self.config.emit_events:
                self.sink.emit(make_event("win", request_id=req.request_id, campaign_id=ad.campaign_id,
                                          ad_id=ad.ad_id, user_key=req.user_key, segment=req.segment,
                                          price_cpm=result.price_cpm, relevance=w.candidate.relevance))
        self.latency.add((time.perf_counter() - t0) * 1000)
        return resp

    def track(self, etype: str, token: str) -> bool:
        """Impression / click beacon. Only signed tokens from our own responses are accepted."""
        if etype not in ("impression", "click"):
            return False
        p = self.signer.verify(token)
        if p is None:
            return False
        self.sink.emit(make_event(etype, request_id=p["r"], campaign_id=p["c"], ad_id=p["a"],
                                  user_key=p["u"], segment=p["s"]))
        return True

    def metrics(self) -> dict:
        return {
            "latency": self.latency.percentiles(),
            "counters": dict(self.counters),
            "local_ctx_cache": {"size": len(self.lru), "hits": self.lru.hits, "misses": self.lru.misses},
            "ads": len(self.index),
            "embedder": self.embedder.name,
            "exhausted_campaigns": len(self.exhausted),
        }
