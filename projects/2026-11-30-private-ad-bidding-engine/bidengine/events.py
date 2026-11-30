"""Event publishing to Kafka (and the Flink-output consumer that feeds Redis).

Every event is checked against an allow-list of fields before it is produced, so a
code change cannot silently start publishing a raw identifier to the stream.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Protocol

log = logging.getLogger(__name__)

EVENTS_TOPIC = "ad-events"
STATS_TOPIC = "campaign-stats"
SEGMENT_TOPIC = "segment-stats"
EVENT_TYPES = frozenset({"win", "impression", "click"})
ALLOWED_EVENT_FIELDS = frozenset(
    {"type", "ts", "request_id", "campaign_id", "ad_id", "user_key", "segment", "price_cpm", "relevance"}
)


class PrivacyViolation(ValueError):
    pass


def make_event(etype: str, *, request_id: str, campaign_id: str, ad_id: str,
               user_key: str | None, segment: str, price_cpm: float = 0.0,
               relevance: float | None = None, ts_ms: int | None = None) -> dict:
    ev = {
        "type": etype,
        "ts": int(time.time() * 1000) if ts_ms is None else ts_ms,
        "request_id": request_id,
        "campaign_id": campaign_id,
        "ad_id": ad_id,
        "user_key": user_key,
        "segment": segment,
        "price_cpm": float(price_cpm),
    }
    if relevance is not None:
        ev["relevance"] = round(float(relevance), 4)
    check_event(ev)
    return ev


def check_event(ev: dict) -> None:
    extra = set(ev) - ALLOWED_EVENT_FIELDS
    if extra:
        raise PrivacyViolation(f"event has non-allow-listed fields: {sorted(extra)}")
    if ev.get("type") not in EVENT_TYPES:
        raise PrivacyViolation(f"unknown event type: {ev.get('type')!r}")
    uk = ev.get("user_key")
    if uk is not None and (len(uk) != 32 or any(ch not in "0123456789abcdef" for ch in uk)):
        raise PrivacyViolation("user_key must be a 32-hex-char pseudonym")


class EventSink(Protocol):
    def emit(self, ev: dict) -> None: ...
    def flush(self, timeout: float = 5.0) -> int: ...


class MemorySink:
    def __init__(self):
        self.events: list[dict] = []

    def emit(self, ev: dict) -> None:
        check_event(ev)
        self.events.append(ev)

    def flush(self, timeout: float = 5.0) -> int:
        return 0


class NullSink(MemorySink):
    def emit(self, ev: dict) -> None:
        check_event(ev)


class KafkaSink:
    """Async, batched producer. emit() never blocks the request path."""

    def __init__(self, bootstrap: str, topic: str = EVENTS_TOPIC, **conf):
        from confluent_kafka import Producer

        self.topic = topic
        self.dropped = 0
        self._p = Producer({
            "bootstrap.servers": bootstrap,
            "linger.ms": 5,
            "batch.num.messages": 10_000,
            "compression.type": "lz4",
            "acks": "1",
            "queue.buffering.max.messages": 500_000,
            **conf,
        })

    def emit(self, ev: dict) -> None:
        check_event(ev)
        key = ev["campaign_id"].encode()
        try:
            self._p.produce(self.topic, json.dumps(ev, separators=(",", ":")).encode(), key=key)
        except BufferError:
            self.dropped += 1  # local queue full: drop telemetry rather than stall bidding
        self._p.poll(0)

    def flush(self, timeout: float = 5.0) -> int:
        return self._p.flush(timeout)


def parse_stats_message(value: bytes) -> dict | None:
    """A row emitted by the Flink campaign_stats job (JSON)."""
    try:
        row = json.loads(value)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    if not isinstance(row, dict) or not row.get("campaign_id"):
        return None
    return row


def run_stats_sink(bootstrap: str, store, loop_runner, topic: str = STATS_TOPIC,
                   group: str = "bidengine-stats-sink", max_batches: int | None = None,
                   poll_timeout: float = 1.0) -> int:
    """Consume Flink aggregates and fold them into the store. Returns rows applied.

    `loop_runner` runs a coroutine to completion (e.g. an asyncio.Runner().run).
    Offsets are committed after the store write, so delivery is at-least-once.
    """
    from confluent_kafka import Consumer

    c = Consumer({"bootstrap.servers": bootstrap, "group.id": group,
                  "auto.offset.reset": "earliest", "enable.auto.commit": False})
    c.subscribe([topic])
    applied = 0
    batches = 0
    try:
        while max_batches is None or batches < max_batches:
            msgs = c.consume(num_messages=500, timeout=poll_timeout)
            batches += 1
            rows = []
            for m in msgs:
                if m.error():
                    log.warning("kafka error: %s", m.error())
                    continue
                row = parse_stats_message(m.value())
                if row:
                    rows.append(row)
            if rows:
                applied += loop_runner(store.add_campaign_stats(rows))
            if msgs:
                c.commit(asynchronous=False)
    finally:
        c.close()
    return applied
