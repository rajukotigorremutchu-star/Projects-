"""HTTP API (FastAPI). Run: uvicorn bidengine.api:app --workers N"""
from __future__ import annotations

import asyncio
import contextlib

import orjson
from fastapi import FastAPI, Request, Response

from .config import build_engine_from_env
from .engine import BidEngine


def _json(obj, status: int = 200) -> Response:
    return Response(orjson.dumps(obj), status_code=status, media_type="application/json")


def create_app(engine: BidEngine | None = None) -> FastAPI:
    holder: dict = {}

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        eng = engine or build_engine_from_env()
        holder["engine"] = eng
        try:
            await eng.refresh()
        except Exception:
            pass
        task = asyncio.create_task(eng.refresh_forever())
        try:
            yield
        finally:
            task.cancel()
            await eng.drain()
            eng.sink.flush(5.0)
            await eng.store.close()

    app = FastAPI(title="bidengine", lifespan=lifespan)

    @app.post("/bid")
    async def bid(request: Request) -> Response:
        try:
            raw = orjson.loads(await request.body())
        except orjson.JSONDecodeError:
            return _json({"error": "invalid JSON"}, 400)
        resp = await holder["engine"].bid(raw)
        return _json(resp, 400 if "error" in resp else 200)

    @app.post("/events/{etype}")
    async def event(etype: str, request: Request) -> Response:
        try:
            body = orjson.loads(await request.body())
        except orjson.JSONDecodeError:
            return _json({"error": "invalid JSON"}, 400)
        token = body.get("token") if isinstance(body, dict) else None
        if not isinstance(token, str) or not holder["engine"].track(etype, token):
            return _json({"error": "invalid event type or token"}, 400)
        return _json({"ok": True}, 202)

    @app.get("/healthz")
    async def healthz() -> Response:
        return _json({"ok": True})

    @app.get("/metrics")
    async def metrics() -> Response:
        return _json(holder["engine"].metrics())

    return app


app = create_app()
