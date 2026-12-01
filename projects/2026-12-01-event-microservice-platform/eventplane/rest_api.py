"""REST front end (FastAPI).

POST /v1/events          one event; 201 created, 200 duplicate, 422 invalid, 503 not stored
POST /v1/events/batch    up to MAX_BATCH_REQUEST events; per-event results
GET  /v1/events/{id}     read back from PostgreSQL
POST /v1/tenants         register a tenant
GET  /v1/tenants/{t}/windows  windowed counts from the MongoDB read model
GET  /v1/tenants/{t}/daily    daily rollups from the MongoDB read model
GET  /healthz, /metrics
"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import orjson
from fastapi import FastAPI, Request
from fastapi.responses import Response

from .config import Settings
from .core import IngestCore, Overloaded
from .models import TENANT_ID_RE, utcnow


def _json(body: Any, status: int = 200, headers: dict | None = None) -> Response:
    return Response(orjson.dumps(body, default=str), status_code=status,
                    media_type="application/json", headers=headers)


def _error(status: int, message: str, field: str | None = None) -> Response:
    err: dict[str, Any] = {"message": message}
    if field:
        err["field"] = field
    headers = {"Retry-After": "1"} if status == 503 else None
    return _json({"error": err}, status, headers)


async def _body(request: Request) -> Any:
    raw = await request.body()
    try:
        return orjson.loads(raw)
    except orjson.JSONDecodeError:
        return _INVALID


_INVALID = object()


def _parse_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def create_app(settings: Settings | None = None, store=None, read_model=None, clock=None) -> FastAPI:
    """store/read_model/clock are injectable for tests; by default the app connects to
    PostgreSQL and MongoDB from Settings."""
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        nonlocal store, read_model
        own_store = store is None
        own_reader = read_model is None
        if own_store:
            from .store import PgEventStore
            store = await PgEventStore.connect(settings.pg_dsn, settings.pg_pool_min, settings.pg_pool_max)
        if own_reader:
            from .readmodel import AsyncReadModel
            read_model = AsyncReadModel(settings.mongo_uri, settings.mongo_db)
        core = IngestCore(store, settings, clock or utcnow)
        await core.start()
        app.state.core, app.state.store, app.state.read_model = core, store, read_model
        try:
            yield
        finally:
            await core.close()  # flush queued batches before closing the pool
            if own_reader:
                await read_model.close()
            if own_store:
                await store.close()

    app = FastAPI(title="eventplane ingest", version="0.1.0", lifespan=lifespan)

    @app.post("/v1/events")
    async def publish_one(request: Request):
        body = await _body(request)
        if body is _INVALID:
            return _error(400, "request body is not valid JSON")
        try:
            [result] = await app.state.core.publish([body])
        except Overloaded as exc:
            return _error(503, str(exc))
        except Exception:  # storage unavailable: not acknowledged, client should retry
            return _error(503, "event was not stored; retry with the same event_id")
        if result.status == "rejected":
            return _json({"event_id": result.event_id, "status": "rejected",
                          "error": {"field": result.error_field, "message": result.error}}, 422)
        return _json(result.as_dict(), 201 if result.status == "created" else 200)

    @app.post("/v1/events/batch")
    async def publish_batch(request: Request):
        body = await _body(request)
        if body is _INVALID:
            return _error(400, "request body is not valid JSON")
        events = body.get("events") if isinstance(body, dict) else None
        if not isinstance(events, list) or not events:
            return _error(422, "body must be {\"events\": [...]} with at least one event", "events")
        if len(events) > settings.max_batch_request:
            return _error(413, f"at most {settings.max_batch_request} events per batch", "events")
        try:
            results = await app.state.core.publish(events)
        except Overloaded as exc:
            return _error(503, str(exc))
        except Exception:
            return _error(503, "batch was not stored; retry with the same event_ids")
        summary = {"created": 0, "duplicate": 0, "rejected": 0}
        for r in results:
            summary[r.status] += 1
        return _json({"summary": summary, "results": [r.as_dict() for r in results]})

    @app.get("/v1/events/{event_id}")
    async def get_event(event_id: str):
        event = await app.state.store.get_event(event_id)
        if event is None:
            return _error(404, "event not found")
        return _json(event)

    @app.post("/v1/tenants")
    async def create_tenant(request: Request):
        body = await _body(request)
        if not isinstance(body, dict) or not isinstance(body.get("tenant_id"), str) \
                or not TENANT_ID_RE.match(body["tenant_id"]):
            return _error(422, "tenant_id must match " + TENANT_ID_RE.pattern, "tenant_id")
        name = body.get("name") if isinstance(body.get("name"), str) else body["tenant_id"]
        created = await app.state.store.create_tenant(body["tenant_id"], name)
        return _json({"tenant_id": body["tenant_id"], "created": created}, 201 if created else 200)

    @app.get("/v1/tenants/{tenant_id}/windows")
    async def windows(tenant_id: str, event_type: str | None = None,
                      start: str | None = None, end: str | None = None):
        try:
            s, e = _parse_dt(start), _parse_dt(end)
        except ValueError:
            return _error(422, "start/end must be ISO 8601 timestamps")
        rows = await app.state.read_model.window_counts(tenant_id, event_type, s, e)
        for r in rows:
            r.pop("_id", None)
        return _json({"tenant_id": tenant_id, "windows": rows})

    @app.get("/v1/tenants/{tenant_id}/daily")
    async def daily(tenant_id: str):
        rows = await app.state.read_model.daily(tenant_id)
        for r in rows:
            r.pop("_id", None)
        return _json({"tenant_id": tenant_id, "days": rows})

    @app.get("/healthz")
    async def healthz():
        return _json({"ok": True, "pid": os.getpid()})

    @app.get("/metrics")
    async def metrics():
        return _json({"pid": os.getpid(), **app.state.core.metrics()})

    return app


def app_factory() -> FastAPI:
    """Entry point for `uvicorn --factory eventplane.rest_api:app_factory`."""
    return create_app()
