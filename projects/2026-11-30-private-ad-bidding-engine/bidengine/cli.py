"""Command line: catalog generation, offline relevance eval, traffic simulator, stats sink."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys

from .catalog import CATEGORIES, generate_catalog, generate_context, load_catalog, save_catalog


def cmd_gen_catalog(a) -> int:
    ads = generate_catalog(a.n, seed=a.seed)
    save_catalog(ads, a.out)
    print(f"wrote {len(ads)} ads ({len({x.campaign_id for x in ads})} campaigns) to {a.out}")
    return 0


def cmd_eval_relevance(a) -> int:
    """Top-1 category agreement between a page and its most relevant eligible ad."""
    from .embeddings import HashingEmbedder
    from .index import AdIndex
    from .privacy import scrub_text, sanitize_url

    ads = load_catalog(a.catalog) if a.catalog else generate_catalog(a.n_ads)
    emb = HashingEmbedder(dim=a.dim)
    index = AdIndex(ads, emb)
    if a.eval_file:
        return _eval_file(a, index, emb)
    rng = random.Random(a.seed)
    hits = filled = 0
    per_cat: dict[str, list[int]] = {c: [0, 0] for c in CATEGORIES}
    for _ in range(a.n):
        cat, page = generate_context(rng)
        text = f"{sanitize_url(page['url']).replace('/', ' ').replace('-', ' ')} {scrub_text(page['title'] + ' ' + page['text'])}"
        cands = index.search(emb.embed_one(text), 1, "US", "desktop", min_relevance=0.12)
        per_cat[cat][1] += 1
        if cands:
            filled += 1
            if cands[0].ad.category == cat:
                hits += 1
                per_cat[cat][0] += 1
    out = {"contexts": a.n, "fill_rate": round(filled / a.n, 4),
           "top1_category_accuracy": round(hits / max(filled, 1), 4),
           "per_category_accuracy": {c: round(h / max(n, 1), 3) for c, (h, n) in per_cat.items()},
           "embedder": emb.name, "ads": len(ads)}
    print(json.dumps(out, indent=2))
    return 0


def _eval_file(a, index, emb) -> int:
    """Hand-written pages (literal vs paraphrased); reports top-1 category accuracy per kind."""
    rows = [json.loads(line) for line in open(a.eval_file, encoding="utf-8") if line.strip()]
    by_kind: dict[str, list[int]] = {}
    misses = []
    for r in rows:
        cands = index.search(emb.embed_one(r["text"]), 1, "US", "desktop", min_relevance=0.0)
        got = cands[0].ad.category if cands else None
        ok = int(got == r["category"])
        k = by_kind.setdefault(r["kind"], [0, 0])
        k[0] += ok
        k[1] += 1
        if not ok:
            misses.append({"text": r["text"], "expected": r["category"], "got": got})
    out = {"embedder": emb.name, "ads": len(index),
           "top1_accuracy": {k: f"{h}/{n}" for k, (h, n) in by_kind.items()}, "misses": misses}
    print(json.dumps(out, indent=2))
    return 0


def cmd_simulate(a) -> int:
    import aiohttp

    from .catalog import generate_bid_request

    async def run() -> dict:
        rng = random.Random(a.seed)
        stats = {"bids": 0, "fills": 0, "impressions": 0, "clicks": 0, "errors": 0}
        sem = asyncio.Semaphore(a.concurrency)
        async with aiohttp.ClientSession() as s:
            async def one(i: int) -> None:
                _, req = generate_bid_request(rng, i)
                async with sem:
                    try:
                        async with s.post(f"{a.url}/bid", json=req) as r:
                            body = await r.json()
                        stats["bids"] += 1
                        if not body.get("fill"):
                            return
                        stats["fills"] += 1
                        tok = {"token": body["token"]}
                        async with s.post(f"{a.url}/events/impression", json=tok) as r:
                            r.raise_for_status()
                        stats["impressions"] += 1
                        # Simulated users click more on relevant ads.
                        if rng.random() < 0.002 + 0.08 * body["relevance"] ** 2:
                            async with s.post(f"{a.url}/events/click", json=tok) as r:
                                r.raise_for_status()
                            stats["clicks"] += 1
                    except (aiohttp.ClientError, KeyError, ValueError):
                        stats["errors"] += 1
            await asyncio.gather(*(one(i) for i in range(a.n)))
        return stats

    print(json.dumps(asyncio.run(run()), indent=2))
    return 0


def cmd_stats_sink(a) -> int:
    from .events import run_stats_sink
    from .store import RedisStore

    with asyncio.Runner() as runner:
        store = RedisStore(a.redis)
        n = run_stats_sink(a.bootstrap, store, runner.run, max_batches=a.max_batches)
        runner.run(store.close())
    print(f"applied {n} campaign-stats rows")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="bidengine")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("gen-catalog", help="write a synthetic ad catalog (JSONL)")
    g.add_argument("--n", type=int, default=2000)
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--out", default="data/ads.jsonl")
    g.set_defaults(fn=cmd_gen_catalog)

    e = sub.add_parser("eval-relevance", help="offline top-1 category agreement")
    e.add_argument("--catalog")
    e.add_argument("--n-ads", type=int, default=2000)
    e.add_argument("--n", type=int, default=2000)
    e.add_argument("--dim", type=int, default=384)
    e.add_argument("--seed", type=int, default=11)
    e.add_argument("--eval-file", help="hand-labelled JSONL (category, kind, text) instead of synthetic pages")
    e.set_defaults(fn=cmd_eval_relevance)

    s = sub.add_parser("simulate", help="send bids + impression/click beacons to a running API")
    s.add_argument("--url", default="http://localhost:8080")
    s.add_argument("--n", type=int, default=5000)
    s.add_argument("--concurrency", type=int, default=64)
    s.add_argument("--seed", type=int, default=3)
    s.set_defaults(fn=cmd_simulate)

    k = sub.add_parser("stats-sink", help="consume Flink campaign-stats into Redis")
    k.add_argument("--bootstrap", default=os.environ.get("KAFKA_BOOTSTRAP", "localhost:29092"))
    k.add_argument("--redis", default=os.environ.get("REDIS_URL", "redis://localhost:6379/0"))
    k.add_argument("--max-batches", type=int, default=None)
    k.set_defaults(fn=cmd_stats_sink)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
