"""gRPC front end: IngestService (writes) and QueryService (reads)."""
from __future__ import annotations

import asyncio
import logging
import signal
from datetime import datetime, timezone

import grpc
import orjson
from google.protobuf.timestamp_pb2 import Timestamp

from .config import Settings
from .core import IngestCore, Overloaded, PublishResult
from .rpc import eventplane_pb2 as pb
from .rpc import eventplane_pb2_grpc as pb_grpc

log = logging.getLogger(__name__)

_STATUS = {"created": pb.PublishResult.CREATED, "duplicate": pb.PublishResult.DUPLICATE,
           "rejected": pb.PublishResult.REJECTED}


def event_to_raw(e: pb.Event) -> dict:
    """Convert a proto Event to the dict shape parse_event validates, so both
    transports share exactly one set of rules."""
    raw: dict = {"event_id": e.event_id, "tenant_id": e.tenant_id, "event_type": e.event_type}
    if e.HasField("occurred_at"):
        raw["occurred_at"] = e.occurred_at.ToDatetime(tzinfo=timezone.utc).isoformat()
    if e.payload_json:
        try:
            raw["payload"] = orjson.loads(e.payload_json)
        except orjson.JSONDecodeError:
            raw["payload"] = _BAD_JSON
    return raw


class _BadJson:
    """Sentinel that fails the payload type check with a clear message."""


_BAD_JSON = _BadJson()


def _ts(dt: datetime | str) -> Timestamp:
    if isinstance(dt, str):
        dt = datetime.fromisoformat(dt)
    t = Timestamp()
    t.FromDatetime(dt.astimezone(timezone.utc))
    return t


def _result(r: PublishResult) -> pb.PublishResult:
    return pb.PublishResult(event_id=r.event_id or "", status=_STATUS[r.status],
                            error_field=r.error_field or "", error=r.error or "")


class IngestServicer(pb_grpc.IngestServiceServicer):
    def __init__(self, core: IngestCore, max_batch: int = 1000):
        self.core = core
        self.max_batch = max_batch

    async def _publish(self, events, context):
        try:
            return await self.core.publish([event_to_raw(e) for e in events])
        except Overloaded as exc:
            await context.abort(grpc.StatusCode.RESOURCE_EXHAUSTED, str(exc))
        except Exception:
            log.exception("publish failed")
            await context.abort(grpc.StatusCode.UNAVAILABLE, "not stored; retry with the same event_id")

    async def Publish(self, request, context):
        [r] = await self._publish([request.event], context)
        return _result(r)

    async def PublishBatch(self, request, context):
        if not request.events:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "events must not be empty")
        if len(request.events) > self.max_batch:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"at most {self.max_batch} events per batch")
        results = await self._publish(request.events, context)
        return pb.PublishBatchResponse(results=[_result(r) for r in results])


class QueryServicer(pb_grpc.QueryServiceServicer):
    def __init__(self, store, read_model):
        self.store = store
        self.read_model = read_model

    async def GetEvent(self, request, context):
        e = await self.store.get_event(request.event_id)
        if e is None:
            await context.abort(grpc.StatusCode.NOT_FOUND, "event not found")
        event = pb.Event(event_id=e["event_id"], tenant_id=e["tenant_id"], event_type=e["event_type"],
                         occurred_at=_ts(e["occurred_at"]),
                         payload_json=orjson.dumps(e["payload"], option=orjson.OPT_SORT_KEYS).decode())
        return pb.StoredEvent(event=event, seq=e["seq"], received_at=_ts(e["received_at"]))

    async def GetWindowCounts(self, request, context):
        if not request.tenant_id:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "tenant_id is required")
        start = request.start.ToDatetime(tzinfo=timezone.utc) if request.HasField("start") else None
        end = request.end.ToDatetime(tzinfo=timezone.utc) if request.HasField("end") else None
        rows = await self.read_model.window_counts(request.tenant_id, request.event_type or None, start, end)
        return pb.WindowCountsResponse(windows=[
            pb.WindowCount(tenant_id=r["tenant_id"], event_type=r["event_type"],
                           window_start=_ts(r["window_start"]), window_end=_ts(r["window_end"]),
                           count=int(r["count"]), source=r.get("source", ""))
            for r in rows])


async def build_server(core: IngestCore, store, read_model, address: str) -> tuple[grpc.aio.Server, int]:
    server = grpc.aio.server(options=[
        ("grpc.so_reuseport", 1),  # several processes can share one port
        # gRPC core queues calls the Python server has not picked up yet. By default it
        # keeps 1,000 (hard limit 3,000) and cancels older ones, which showed up as
        # CANCELLED errors on the client above ~3,000 concurrent calls. Raise the limits
        # so bursts wait in the queue instead; backpressure is enforced by the batcher.
        ("grpc.server.max_pending_requests", 50_000),
        ("grpc.server.max_pending_requests_hard_limit", 50_000),
        ("grpc.server_max_unrequested_time_in_server", 120),
    ])
    pb_grpc.add_IngestServiceServicer_to_server(IngestServicer(core, core.settings.max_batch_request), server)
    pb_grpc.add_QueryServiceServicer_to_server(QueryServicer(store, read_model), server)
    port = server.add_insecure_port(address)
    return server, port


async def serve(address: str = "0.0.0.0:50051", settings: Settings | None = None) -> None:
    from .readmodel import AsyncReadModel
    from .store import PgEventStore
    settings = settings or Settings()
    store = await PgEventStore.connect(settings.pg_dsn, settings.pg_pool_min, settings.pg_pool_max)
    read_model = AsyncReadModel(settings.mongo_uri, settings.mongo_db)
    core = IngestCore(store, settings)
    await core.start()
    server, port = await build_server(core, store, read_model, address)
    await server.start()
    log.info("gRPC listening on %s", address)
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop.set)
    await stop.wait()
    await server.stop(grace=5)  # finish in-flight calls (their batches commit) ...
    await core.close()          # ... then flush anything still queued
    await read_model.close()
    await store.close()
