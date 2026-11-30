"""Build an engine from environment variables (used by the API and the CLI)."""
from __future__ import annotations

import logging
import os

from .catalog import generate_catalog, load_catalog
from .embeddings import make_embedder
from .engine import BidEngine, EngineConfig
from .events import KafkaSink, NullSink
from .store import InMemoryStore, RedisStore

log = logging.getLogger(__name__)
DEV_SECRET = "dev-only-secret-change-me-0123456789"


def build_engine_from_env(env: dict | None = None) -> BidEngine:
    env = os.environ if env is None else env
    catalog_path = env.get("CATALOG_PATH")
    ads = load_catalog(catalog_path) if catalog_path else generate_catalog(int(env.get("N_ADS", "2000")))
    secret = env.get("ENGINE_SECRET") or DEV_SECRET
    if secret == DEV_SECRET:
        log.warning("ENGINE_SECRET not set: using the development secret")
    redis_url = env.get("REDIS_URL")
    store = RedisStore(redis_url) if redis_url else InMemoryStore()
    kafka = env.get("KAFKA_BOOTSTRAP")
    sink = KafkaSink(kafka) if kafka else NullSink()
    embedder = make_embedder(
        env.get("EMBEDDER", "hashing"),
        dim=env.get("EMBED_DIM", "384"),
        base_url=env.get("EMBEDDINGS_URL"),
        model=env.get("EMBEDDINGS_MODEL"),
        api_key=env.get("EMBEDDINGS_API_KEY"),
    )
    cfg = EngineConfig(top_k=int(env.get("TOP_K", "24")),
                       min_relevance=float(env.get("MIN_RELEVANCE", "0.12")))
    return BidEngine(ads, store, sink, secret.encode(), embedder=embedder, config=cfg,
                     rotation_seconds=int(env.get("PSEUDONYM_ROTATION_S", "86400")))
