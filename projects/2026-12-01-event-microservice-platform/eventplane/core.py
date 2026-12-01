"""Transport-independent ingest logic shared by the REST and gRPC services."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Sequence

from .batcher import GroupCommitBatcher, Overloaded
from .config import Settings
from .models import Event, ValidationError, parse_event, utcnow

__all__ = ["IngestCore", "PublishResult", "Overloaded"]


@dataclass(slots=True)
class PublishResult:
    event_id: str | None
    status: str  # created | duplicate | rejected
    error_field: str | None = None
    error: str | None = None

    def as_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {"event_id": self.event_id, "status": self.status}
        if self.error:
            d["error"] = {"field": self.error_field, "message": self.error}
        return d


class IngestCore:
    def __init__(self, store, settings: Settings | None = None, clock: Callable[[], datetime] = utcnow):
        self.settings = settings or Settings()
        self.store = store
        self.clock = clock
        s = self.settings
        self.batcher = GroupCommitBatcher(store.insert_batch, s.batch_max_events, s.batch_max_wait_ms,
                                          s.batch_max_inflight, s.max_queued_events)
        self.inflight = 0
        self.max_inflight = 0
        self.counts = {"created": 0, "duplicate": 0, "rejected": 0, "unavailable": 0}

    async def start(self) -> None:
        await self.batcher.start()

    async def close(self) -> None:
        await self.batcher.close()

    async def publish(self, raw_events: Sequence[Any]) -> list[PublishResult]:
        """Validate and durably store events. Raises Overloaded or a storage error
        when nothing could be stored; per-event validation failures are results."""
        self.inflight += 1
        self.max_inflight = max(self.max_inflight, self.inflight)
        try:
            return await self._publish(raw_events)
        finally:
            self.inflight -= 1

    async def _publish(self, raw_events: Sequence[Any]) -> list[PublishResult]:
        now = self.clock()
        results: list[PublishResult | None] = [None] * len(raw_events)
        valid: list[Event] = []
        positions: list[int] = []
        for i, raw in enumerate(raw_events):
            try:
                event = parse_event(raw, now)
            except ValidationError as exc:
                eid = raw.get("event_id") if isinstance(raw, dict) and isinstance(raw.get("event_id"), str) else None
                results[i] = PublishResult(eid, "rejected", exc.field, exc.message)
                continue
            if not await self.store.tenant_exists(event.tenant_id):
                results[i] = PublishResult(event.event_id, "rejected", "tenant_id", "unknown tenant")
                continue
            valid.append(event)
            positions.append(i)
        if valid:
            try:
                statuses = await self.batcher.submit(valid)
            except Exception:
                self.counts["unavailable"] += len(valid)
                raise
            for pos, event, status in zip(positions, valid, statuses):
                results[pos] = PublishResult(event.event_id, status)
        for r in results:
            self.counts[r.status] += 1  # type: ignore[union-attr]
        return results  # type: ignore[return-value]

    def metrics(self) -> dict[str, Any]:
        return {"requests_inflight": self.inflight, "max_requests_inflight": self.max_inflight,
                "events": dict(self.counts), "group_commit": self.batcher.stats.as_dict()}
