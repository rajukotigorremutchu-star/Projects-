from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from eventplane.config import Settings
from eventplane.readmodel import InMemoryReadModel
from eventplane.rest_api import create_app
from eventplane.store import InMemoryEventStore

from .conftest import fixed_clock, make_event

W0 = datetime(2026, 12, 1, 11, 58, tzinfo=timezone.utc)
W1 = datetime(2026, 12, 1, 11, 59, tzinfo=timezone.utc)


@pytest.fixture
def store():
    return InMemoryEventStore(["acme", "globex"])


@pytest.fixture
def client(store):
    reader = InMemoryReadModel(windows=[
        {"tenant_id": "acme", "event_type": "order.created", "window_start": W0, "window_end": W1, "count": 3, "source": "stream"},
        {"tenant_id": "acme", "event_type": "order.paid", "window_start": W1, "window_end": W1, "count": 1, "source": "batch"},
    ])
    app = create_app(Settings(batch_max_wait_ms=1, max_batch_request=5), store, reader, clock=fixed_clock)
    with TestClient(app) as c:
        yield c


def test_publish_created_then_duplicate(client, store):
    r = client.post("/v1/events", json=make_event(1))
    assert r.status_code == 201 and r.json() == {"event_id": "evt_00000001", "status": "created"}
    r = client.post("/v1/events", json=make_event(1, payload={"changed": True}))
    assert r.status_code == 200 and r.json()["status"] == "duplicate"
    assert store.events["evt_00000001"]["payload"] == {"user_id": "u1"}  # first write wins


def test_read_back(client):
    client.post("/v1/events", json=make_event(7))
    r = client.get("/v1/events/evt_00000007")
    assert r.status_code == 200 and r.json()["payload"] == {"user_id": "u7"}
    assert client.get("/v1/events/missing_0001").status_code == 404


def test_invalid_json_and_validation_errors(client):
    assert client.post("/v1/events", content=b"{not json").status_code == 400
    r = client.post("/v1/events", json=make_event(1, event_type="Bad Type"))
    assert r.status_code == 422 and r.json()["error"]["field"] == "event_type"
    r = client.post("/v1/events", json=make_event(1, tenant_id="unknown"))
    assert r.status_code == 422 and r.json()["error"]["message"] == "unknown tenant"


def test_batch_reports_each_event(client, store):
    events = [make_event(1), make_event(2, event_id="bad"), make_event(1), make_event(3, tenant_id="globex")]
    r = client.post("/v1/events/batch", json={"events": events})
    assert r.status_code == 200
    assert r.json()["summary"] == {"created": 2, "duplicate": 1, "rejected": 1}
    assert [x["status"] for x in r.json()["results"]] == ["created", "rejected", "duplicate", "created"]
    assert set(store.events) == {"evt_00000001", "evt_00000003"}


def test_batch_limits(client):
    assert client.post("/v1/events/batch", json={"events": []}).status_code == 422
    assert client.post("/v1/events/batch", json={"events": [make_event(i) for i in range(6)]}).status_code == 413


def test_storage_failure_is_503_and_not_acknowledged(client, store):
    store.fail_next = ConnectionError("db down")
    r = client.post("/v1/events", json=make_event(9))
    assert r.status_code == 503 and r.headers["retry-after"] == "1"
    assert "evt_00000009" not in store.events
    assert client.post("/v1/events", json=make_event(9)).status_code == 201  # retry with the same id


def test_tenants(client):
    assert client.post("/v1/tenants", json={"tenant_id": "initech"}).status_code == 201
    assert client.post("/v1/tenants", json={"tenant_id": "initech"}).status_code == 200
    assert client.post("/v1/tenants", json={"tenant_id": "Bad"}).status_code == 422
    assert client.post("/v1/events", json=make_event(1, tenant_id="initech")).status_code == 201


def test_window_counts_from_read_model(client):
    r = client.get("/v1/tenants/acme/windows", params={"event_type": "order.created"})
    assert r.status_code == 200
    [w] = r.json()["windows"]
    assert w["count"] == 3 and w["source"] == "stream"
    r = client.get("/v1/tenants/acme/windows", params={"start": W1.isoformat()})
    assert [w["event_type"] for w in r.json()["windows"]] == ["order.paid"]
    assert client.get("/v1/tenants/acme/windows", params={"start": "nope"}).status_code == 422


def test_metrics(client):
    client.post("/v1/events", json=make_event(1))
    m = client.get("/metrics").json()
    assert m["events"]["created"] == 1 and m["group_commit"]["batches"] == 1
