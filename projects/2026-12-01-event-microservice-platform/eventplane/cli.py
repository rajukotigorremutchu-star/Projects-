"""Command line: python -m eventplane <command>."""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys

from .config import Settings


async def _with_store(fn):
    from .store import PgEventStore
    s = Settings()
    store = await PgEventStore.connect(s.pg_dsn, 1, 2)
    try:
        return await fn(store)
    finally:
        await store.close()


def cmd_init_db(args) -> int:
    asyncio.run(_with_store(lambda store: asyncio.sleep(0)))
    print("schema ready")
    return 0


def cmd_create_tenant(args) -> int:
    created = asyncio.run(_with_store(lambda store: store.create_tenant(args.tenant_id, args.name or args.tenant_id)))
    print(json.dumps({"tenant_id": args.tenant_id, "created": created}))
    return 0


def cmd_serve_rest(args) -> int:
    import uvicorn
    uvicorn.run("eventplane.rest_api:app_factory", factory=True, host=args.host, port=args.port,
                workers=args.workers, backlog=args.backlog, log_level="warning",
                loop="uvloop", http="httptools", timeout_keep_alive=30)
    return 0


def cmd_serve_grpc(args) -> int:
    from .grpc_server import serve
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(f"{args.host}:{args.port}"))  # grpc.aio runs on the default asyncio loop
    return 0


def cmd_export(args) -> int:
    import asyncpg

    from .exporter import SegmentExporter
    s = Settings()
    logging.basicConfig(level=logging.INFO)

    async def main():
        pool = await asyncpg.create_pool(s.pg_dsn, min_size=1, max_size=2)
        try:
            exp = SegmentExporter(pool, args.landing or s.landing_dir)
            if args.once:
                print(json.dumps({"exported": await exp.drain()}))
            else:
                await exp.run(args.poll)
        finally:
            await pool.close()
    asyncio.run(main())
    return 0


def cmd_gen_tests(args) -> int:
    from . import testgen
    cases = testgen.schema_cases() if args.backend == "schema" else testgen.claude_cases(args.n, args.model)
    accepted, review = testgen.triage(cases)
    if args.merge:
        try:
            with open(args.out) as f:
                existing = json.load(f)["cases"]
        except FileNotFoundError:
            existing = []
        accepted, extra_review = testgen.triage(existing + accepted)
        review += extra_review
    testgen.write_cases(args.out, accepted, args.review, review)
    print(json.dumps({"generated": len(cases), "accepted": len(accepted), "needs_review": len(review)}))
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="eventplane")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init-db", help="create the PostgreSQL schema").set_defaults(fn=cmd_init_db)

    t = sub.add_parser("create-tenant")
    t.add_argument("tenant_id")
    t.add_argument("--name")
    t.set_defaults(fn=cmd_create_tenant)

    r = sub.add_parser("serve-rest", help="REST ingest + query API")
    r.add_argument("--host", default="0.0.0.0")
    r.add_argument("--port", type=int, default=8080)
    r.add_argument("--workers", type=int, default=2)
    r.add_argument("--backlog", type=int, default=16384)
    r.set_defaults(fn=cmd_serve_rest)

    g = sub.add_parser("serve-grpc", help="gRPC ingest + query API (run several for more cores; SO_REUSEPORT)")
    g.add_argument("--host", default="0.0.0.0")
    g.add_argument("--port", type=int, default=50051)
    g.set_defaults(fn=cmd_serve_grpc)

    e = sub.add_parser("export", help="outbox relay: PostgreSQL -> landing JSONL segments")
    e.add_argument("--landing")
    e.add_argument("--once", action="store_true", help="export everything committed so far, then exit")
    e.add_argument("--poll", type=float, default=1.0)
    e.set_defaults(fn=cmd_export)

    tg = sub.add_parser("gen-tests", help="generate + triage contract test cases")
    tg.add_argument("--backend", choices=["schema", "claude"], default="schema")
    tg.add_argument("--n", type=int, default=25)
    tg.add_argument("--model", default="claude-opus-5-5")
    tg.add_argument("--out", default="tests/generated/cases.json")
    tg.add_argument("--review", default="tests/generated/needs_review.json")
    tg.add_argument("--merge", action="store_true", help="add to the existing accepted cases")
    tg.set_defaults(fn=cmd_gen_tests)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
