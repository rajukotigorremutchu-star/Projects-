"""Settings, read from environment variables so every service is configured the same way."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    pg_dsn: str = field(default_factory=lambda: os.environ.get(
        "PG_DSN", "postgresql://ep:ep@localhost:5432/eventplane"))
    pg_pool_min: int = field(default_factory=lambda: _int("PG_POOL_MIN", 2))
    pg_pool_max: int = field(default_factory=lambda: _int("PG_POOL_MAX", 8))
    mongo_uri: str = field(default_factory=lambda: os.environ.get("MONGO_URI", "mongodb://localhost:27017"))
    mongo_db: str = field(default_factory=lambda: os.environ.get("MONGO_DB", "eventplane"))
    landing_dir: str = field(default_factory=lambda: os.environ.get("LANDING_DIR", "var/landing"))
    # Group commit: how many events go into one INSERT, and how long the first
    # event in a batch may wait for company.
    batch_max_events: int = field(default_factory=lambda: _int("BATCH_MAX_EVENTS", 2000))
    batch_max_wait_ms: int = field(default_factory=lambda: _int("BATCH_MAX_WAIT_MS", 2))
    batch_max_inflight: int = field(default_factory=lambda: _int("BATCH_MAX_INFLIGHT", 4))
    # Backpressure: above this many queued events new requests get 503 (not acked).
    max_queued_events: int = field(default_factory=lambda: _int("MAX_QUEUED_EVENTS", 200_000))
    max_batch_request: int = field(default_factory=lambda: _int("MAX_BATCH_REQUEST", 1000))
