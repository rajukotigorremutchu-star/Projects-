from datetime import datetime, timezone

import grpc
import pytest
from google.protobuf.timestamp_pb2 import Timestamp

from eventplane.config import Settings
from eventplane.core import IngestCore
from eventplane.grpc_server import build_server
from eventplane.readmodel import InMemoryReadModel
from eventplane.rpc import eventplane_pb2 as pb
from eventplane.rpc import eventplane_pb2_grpc as pb_grpc
from eventplane.store import InMemoryEventStore

from .conftest import NOW, fixed_clock

W0 = datetime(2026, 12, 1, 11, 58, tzinfo=timezone.utc)


def ts(dt):
    t = Timestamp()
    t.FromDatetime(dt)
    return t


def pb_event(i, **over):
    fields = dict(event_id=f"evt_{i:08d}", tenant_id="acme", event_type="order.created",
                  occurred_at=ts(NOW), payload_json='{"user_id": "u1", "n": 12345678901234}')
    fields.update(over)
    return pb.Event(**fields)


@pytest.fixture
async def stubs():
    store = InMemoryEventStore(["acme"])
    reader = InMemoryReadModel(windows=[{"tenant_id": "acme", "event_type": "order.created", "window_start": W0,
                                         "window_end": W0, "count": 5, "source": "batch"}])
    core = IngestCore(store, Settings(batch_max_wait_ms=1, max_batch_request=3), clock=fixed_clock)
    await core.start()
    server, port = await build_server(core, store, reader, "127.0.0.1:0")
    await server.start()
    channel = grpc.aio.insecure_channel(f"127.0.0.1:{port}")
    yield pb_grpc.IngestServiceStub(channel), pb_grpc.QueryServiceStub(channel), store
    await channel.close()
    await server.stop(None)
    await core.close()


async def test_publish_and_read_back(stubs):
    ingest, query, store = stubs
    r = await ingest.Publish(pb.PublishRequest(event=pb_event(1)))
    assert r.status == pb.PublishResult.CREATED
    r = await ingest.Publish(pb.PublishRequest(event=pb_event(1)))
    assert r.status == pb.PublishResult.DUPLICATE
    got = await query.GetEvent(pb.GetEventRequest(event_id="evt_00000001"))
    assert got.event.tenant_id == "acme" and got.seq == 1
    assert '"n":12345678901234' in got.event.payload_json  # integers survive (no Struct float conversion)


async def test_validation_shared_with_rest(stubs):
    ingest, _, store = stubs
    r = await ingest.Publish(pb.PublishRequest(event=pb_event(2, payload_json="[1,2]")))
    assert r.status == pb.PublishResult.REJECTED and r.error_field == "payload"
    r = await ingest.Publish(pb.PublishRequest(event=pb_event(2, payload_json="{oops")))
    assert r.status == pb.PublishResult.REJECTED and r.error_field == "payload"
    e = pb_event(3)
    e.ClearField("occurred_at")
    r = await ingest.Publish(pb.PublishRequest(event=e))
    assert r.status == pb.PublishResult.REJECTED and r.error_field == "occurred_at"
    assert store.events == {}


async def test_publish_batch(stubs):
    ingest, _, store = stubs
    r = await ingest.PublishBatch(pb.PublishBatchRequest(events=[pb_event(1), pb_event(2, tenant_id="nope"), pb_event(3)]))
    assert [x.status for x in r.results] == [pb.PublishResult.CREATED, pb.PublishResult.REJECTED, pb.PublishResult.CREATED]
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await ingest.PublishBatch(pb.PublishBatchRequest(events=[pb_event(i) for i in range(4)]))
    assert exc.value.code() == grpc.StatusCode.INVALID_ARGUMENT


async def test_storage_failure_is_unavailable(stubs):
    ingest, _, store = stubs
    store.fail_next = ConnectionError("db down")
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await ingest.Publish(pb.PublishRequest(event=pb_event(5)))
    assert exc.value.code() == grpc.StatusCode.UNAVAILABLE
    assert store.events == {}


async def test_query_errors_and_windows(stubs):
    _, query, _ = stubs
    with pytest.raises(grpc.aio.AioRpcError) as exc:
        await query.GetEvent(pb.GetEventRequest(event_id="missing_001"))
    assert exc.value.code() == grpc.StatusCode.NOT_FOUND
    r = await query.GetWindowCounts(pb.WindowCountsRequest(tenant_id="acme"))
    assert [(w.event_type, w.count, w.source) for w in r.windows] == [("order.created", 5, "batch")]
