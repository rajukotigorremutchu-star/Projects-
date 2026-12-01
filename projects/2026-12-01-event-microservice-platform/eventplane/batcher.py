"""Group commit: many concurrent requests share one INSERT and one fsync.

Each request awaits a future that resolves only after the batch containing its
events has committed. If the commit fails, every request in that batch gets the
exception and returns an error, so nothing is acknowledged without being stored.
"""
from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Awaitable, Callable, Sequence

from .models import Event

Sink = Callable[[Sequence[Event]], Awaitable[list[str]]]


class Overloaded(RuntimeError):
    """Raised instead of queueing when the backlog is over its limit."""


@dataclass
class BatcherStats:
    batches: int = 0
    events: int = 0
    failed_batches: int = 0
    max_batch: int = 0
    queued: int = 0
    max_queued: int = 0
    commit_seconds: float = 0.0
    rejected_overload: int = 0

    def as_dict(self) -> dict:
        avg = self.events / self.batches if self.batches else 0.0
        return {**self.__dict__, "avg_batch": round(avg, 1),
                "avg_commit_ms": round(1000 * self.commit_seconds / self.batches, 2) if self.batches else 0.0}


@dataclass
class _Pending:
    events: Sequence[Event]
    future: asyncio.Future = field(repr=False)


class GroupCommitBatcher:
    def __init__(self, sink: Sink, max_events: int = 2000, max_wait_ms: float = 2.0,
                 max_inflight: int = 4, max_queued: int = 200_000):
        self._sink = sink
        self._max_events = max_events
        self._max_wait = max_wait_ms / 1000.0
        self._max_queued = max_queued
        self._queue: deque[_Pending] = deque()
        self._wakeup = asyncio.Event()
        self._slots = asyncio.Semaphore(max_inflight)
        self._tasks: set[asyncio.Task] = set()
        self._runner: asyncio.Task | None = None
        self._closing = False
        self.stats = BatcherStats()

    async def start(self) -> None:
        if self._runner is None:
            self._runner = asyncio.create_task(self._run(), name="group-commit")

    async def close(self) -> None:
        """Flush everything already queued, then stop."""
        self._closing = True
        self._wakeup.set()
        if self._runner:
            await self._runner
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)

    async def submit(self, events: Sequence[Event]) -> list[str]:
        """Queue events; resolves to one status per event ('created' or 'duplicate')."""
        if not events:
            return []
        if self._closing:
            raise Overloaded("shutting down")
        if self.stats.queued + len(events) > self._max_queued:
            self.stats.rejected_overload += len(events)
            raise Overloaded("ingest queue is full")
        fut = asyncio.get_running_loop().create_future()
        self._queue.append(_Pending(events, fut))
        self.stats.queued += len(events)
        self.stats.max_queued = max(self.stats.max_queued, self.stats.queued)
        self._wakeup.set()
        return await fut

    async def _run(self) -> None:
        while True:
            if not self._queue:
                if self._closing:
                    return
                self._wakeup.clear()
                await self._wakeup.wait()
                continue
            # Let a batch fill for up to max_wait unless it is already full.
            if self._queued_events() < self._max_events and not self._closing:
                deadline = time.monotonic() + self._max_wait
                while self._queued_events() < self._max_events and time.monotonic() < deadline:
                    self._wakeup.clear()
                    try:
                        await asyncio.wait_for(self._wakeup.wait(), deadline - time.monotonic())
                    except asyncio.TimeoutError:
                        break
            await self._slots.acquire()
            batch = self._take_batch()
            task = asyncio.create_task(self._commit(batch))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)

    def _queued_events(self) -> int:
        return self.stats.queued

    def _take_batch(self) -> list[_Pending]:
        batch: list[_Pending] = []
        n = 0
        while self._queue and (not batch or n + len(self._queue[0].events) <= self._max_events):
            item = self._queue.popleft()
            batch.append(item)
            n += len(item.events)
        self.stats.queued -= n
        return batch

    async def _commit(self, batch: list[_Pending]) -> None:
        events = [e for p in batch for e in p.events]
        started = time.perf_counter()
        try:
            statuses = await self._sink(events)
            if len(statuses) != len(events):
                raise RuntimeError("sink returned the wrong number of statuses")
        except BaseException as exc:  # noqa: BLE001 - every waiter must hear about it
            self.stats.failed_batches += 1
            for p in batch:
                if not p.future.done():
                    p.future.set_exception(exc)
            if not isinstance(exc, Exception):
                raise
            return
        finally:
            self._slots.release()
        self.stats.batches += 1
        self.stats.events += len(events)
        self.stats.max_batch = max(self.stats.max_batch, len(events))
        self.stats.commit_seconds += time.perf_counter() - started
        i = 0
        for p in batch:
            k = len(p.events)
            if not p.future.done():
                p.future.set_result(statuses[i:i + k])
            i += k
