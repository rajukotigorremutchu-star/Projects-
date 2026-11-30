# bidengine — privacy-preserving real-time ad bidding with contextual relevance (Kafka, Flink, Redis, embeddings)

## Problem
An ad server has a few milliseconds to answer "which ad, at what price?" for every page view. Third-party cookies and raw user ids are going away, so the main signal left is the page itself: match ads to what the page is about, not to who the user is. The engine still has to keep per-campaign click-through rates fresh from a high-volume event stream, enforce budgets and frequency caps across many server processes, and do all of it without storing or publishing raw personal data.

## Architecture
```
 bid request (OpenRTB-like JSON, may contain PII)
      │
      ▼
 ┌──────────── API worker (FastAPI, one process per core) ─────────────┐
 │ privacy.sanitize_request  drop IP/e-mail/device ids/lat-lon/UA,     │
 │                           HMAC pseudonym (rotates daily, consent    │
 │                           only), age bucket, scrub text + URL       │
 │ context embedding         local LRU ─► Redis ctx:{hash} ─► embedder │
 │ AdIndex.search            exact cosine top-k + targeting masks,     │
 │                           budget-exhausted campaigns excluded       │
 │ run_auction               bid × relevance × pCTR, second price,     │
 │                           floor, frequency cap (Redis)              │
 │ win/impression/click ──► Kafka ad-events (allow-listed fields only) │
 └───────────────▲──────────────────────────────────────┬──────────────┘
                 │ refresh every 1 s: CTR + spend         │
              Redis ◄── stats-sink ◄── Kafka campaign-stats ◄── Flink SQL
                                                         segment-stats (k ≥ 20)
```
- `bidengine/privacy.py` – request sanitiser, rotating HMAC pseudonyms, text/URL scrubbing, k-anonymity filter, Laplace noise.
- `bidengine/embeddings.py` – `HashingEmbedder` (offline, deterministic) and `HttpEmbedder` (any OpenAI-compatible `/v1/embeddings` endpoint: OpenAI, vLLM, Ollama, TEI).
- `bidengine/index.py` – in-memory float32 ad matrix, exact top-k, precomputed country/device masks.
- `bidengine/auction.py` – quality-weighted second-price auction with a Beta-prior CTR estimate.
- `bidengine/store.py` – `RedisStore` (context cache, frequency caps, spend, CTR stats) and an in-memory twin for unit tests.
- `bidengine/events.py` – Kafka producer with a field allow-list; consumer that folds Flink output into Redis.
- `bidengine/engine.py` – the request path, signed impression/click tokens, background state refresh.
- `bidengine/api.py` – `POST /bid`, `POST /events/{impression|click}`, `GET /metrics`, `GET /healthz`.
- `flink/campaign_stats.sql` – Flink SQL job: per-campaign 10 s tumbling windows (wins, impressions, clicks, spend) and per-segment 1 min windows released only when ≥ 20 distinct pseudonymous users.
- `docker-compose.yml` – Kafka (KRaft), Flink JobManager/TaskManager + SQL job, Redis, API, stats sink.
- `bench/` – in-process engine benchmark and an open-loop HTTP load generator; `bench/results/` holds the runs quoted below.

## Setup
```
pip install -r requirements-dev.txt      # Python 3.10+
docker compose up -d --build             # full stack; API on :8080, Flink UI on :8081
```

## Usage
```
curl -s localhost:8080/bid -d @data/sample_bid_request.json
python -m bidengine simulate --url http://localhost:8080 --n 20000   # bids + impression/click beacons
curl -s localhost:8080/metrics
redis-cli hgetall cstats:clicks                                      # Flink aggregates, via the stats sink
python -m bidengine eval-relevance --eval-file data/relevance_eval.jsonl
python -m bidengine gen-catalog --n 20000 --out data/ads.jsonl       # then CATALOG_PATH=data/ads.jsonl
```
The sample request contains an e-mail, phone number, IP, coordinates and a publisher user id. The response and the Kafka event carry none of them: only a 32-hex pseudonym (if the user consented) and a coarse segment such as `US|mobile|25-34`.

To use LLM embeddings instead of the offline embedder, set `EMBEDDER=http EMBEDDINGS_URL=https://…/v1 EMBEDDINGS_MODEL=… EMBEDDINGS_API_KEY=…`. Ads are embedded once at start-up; page contexts are embedded once per distinct page and then served from the local LRU or Redis.

## Tests
```
python -m pytest -q                                   # 37 unit/API tests + 3 Testcontainers tests (Redis, Kafka)
RUN_E2E=1 python -m pytest -q tests/test_e2e_stack.py # whole compose stack incl. Flink, ~1 min with images built
```
The Testcontainers tests start real `redis:7-alpine` and `apache/kafka:3.8.1` containers and check: Redis TTLs, caps and spend shared between two engine instances; that every event read back from Kafka is allow-listed and free of the raw identifiers in the request; and that Flink-shaped rows on `campaign-stats` reach Redis (malformed rows skipped). The end-to-end test drives traffic through the API until Flink's windowed aggregates land in Redis and the auction's pCTR moves off its prior. Docker tests are skipped when no Docker daemon is available.

## Performance: target vs measured
**Target:** p99 ad matching under 35 ms at 15,000+ QPS. **This has not been reached or measured at that scale.** What was measured, on one 4 vCPU cloud VM (Intel Xeon @ 2.10 GHz, 16 GB RAM, Python 3.13, 2,000 ads, 384-dim embeddings), with the load generator and the whole compose stack sharing the same 4 vCPUs:

| Run | Throughput | p50 | p99 | p99.9 |
|---|---|---|---|---|
| Engine in-process, in-memory store, 1 process | 2,586 QPS | 0.34 ms | 0.73 ms | 1.19 ms |
| Engine in-process, in-memory store, 4 processes | 8,646 QPS | 0.35 ms | 2.19 ms | 8.71 ms |
| Engine in-process, Redis store, 1 process (sequential) | 882 QPS | 1.05 ms | 3.28 ms | 5.20 ms |
| Engine in-process, Redis store, 4 processes (sequential) | 3,193 QPS | 1.07 ms | 4.73 ms | 10.6 ms |
| HTTP end to end, 4 API workers, 400 QPS offered, 60 s | 400 QPS, 0 errors | 3.2 ms | 12.8 ms | 37 ms |
| HTTP end to end, 600 QPS offered | 600 QPS, 0 errors | 3.0 ms | 18.2 ms | 112 ms |
| HTTP end to end, 800 QPS offered | 800 QPS, 0 errors | 3.1 ms | **20.3 ms** | 40 ms |
| HTTP end to end, 1,000 QPS offered | 1,000 QPS, 0 errors | 4.3 ms | 131 ms | 268 ms |
| HTTP end to end, 1,200 QPS offered | 1,199 QPS, 0 errors | 8.3 ms | 230 ms | 634 ms |

So the highest measured rate that met the 35 ms p99 budget end to end was **800 QPS (p99 20.3 ms)**; at 1,000 QPS the p99 went to 131 ms. "End to end" means HTTP request → sanitise → context cache (local/Redis) → search → auction → Redis frequency-cap read → Kafka event, with Flink consuming the event stream at the same time. Raw outputs are in `bench/results/`. Runs on a shared cloud VM are noisy; an earlier 30 s run at 600 QPS with 3 workers had p99 89 ms.

How to read this:
- The engine itself (sanitise, embed or cache hit, vector search, auction) costs well under a millisecond per request. Most of the per-request cost in the HTTP numbers is Python HTTP handling, the Redis round trips and the load generator competing for the same 4 vCPUs.
- Workers share nothing but Redis, so throughput should scale out by adding API replicas behind a load balancer. At ~800 QPS per 4 vCPU node, 15,000 QPS would need roughly 19 such nodes, fewer once the load generator, Kafka and Flink run on their own machines (an estimate, not measured), or a compiled-language request path.
- Re-run on your own hardware: `python bench/engine_bench.py --procs 4` and `python bench/loadgen.py --qps 1000 --duration 60 --procs 2`. `loadgen` is open-loop (latency counted from the scheduled send time) and exits non-zero if p99 > 35 ms or the target rate is not reached.

## Relevance
- Synthetic traffic (`eval-relevance`, 2,000 pages): the top ad matches the page's category 99.9% of the time. This is close to circular, since pages and ads are generated from the same per-category word lists.
- Hand-written pages (`data/relevance_eval.jsonl`): the offline hashing embedder gets 12/12 pages that use the category's words and 0/12 paraphrases ("How I shaved four minutes off my 5K", "Bringing home a rescue greyhound"). It matches words, not meaning. This is the gap the LLM-embedding backend is for; with the default `MIN_RELEVANCE=0.12` such pages mostly get no ad rather than a wrong one. The HTTP backend is tested against a fake OpenAI-compatible server, not a real model, so no accuracy is claimed for it.

## Design decisions
- **Privacy at the boundary.** The sanitiser is the only code that sees the raw request; everything downstream (cache keys, Redis, Kafka, logs, the response) is built from `SanitizedRequest`. Kafka events go through an allow-list, so adding a field by mistake raises instead of publishing it.
- **Rotating, keyed pseudonyms, consent only.** `HMAC(secret, epoch:user_id)` lets frequency caps work within a day without a stable cross-day id; without consent there is no pseudonym and no age bucket at all, and the request is purely contextual.
- **Aggregate release rules.** Segment reports are suppressed below 20 distinct users in Flink itself; `laplace_count` is available for releasing counts outside the system.
- **Signed beacons.** Impression/click tokens are HMAC-signed, so a client cannot forge clicks to burn a competitor's budget or poison CTR.
- **Exact search.** A single matrix-vector product over a few thousand ads is fast and has no recall loss; an ANN index can replace `AdIndex.search` when the catalog grows to millions.
- **Quality-weighted second price.** Ranking by `bid × relevance × pCTR/prior` lets a relevant ad beat a higher bid; only the best ad per campaign enters, so a campaign never sets its own price.
- **Hot state local, shared state in Redis.** Context vectors are cached in-process and in Redis; CTR and spend are refreshed from Redis every second; per-user caps are read from Redis per request; writes happen off the request path. Each worker also tracks its own spend so it stops a campaign immediately on its own wins.
- **One BLAS thread per process.** With one worker per core, NumPy's default multi-threaded BLAS oversubscribed the CPU: 4 benchmark processes dropped from ~8,000 to under 200 QPS. `bidengine/__init__.py` defaults the thread count to 1.

## Limitations
- The 15,000 QPS / 35 ms p99 target is not demonstrated (see above). All measurements are single-node.
- Budget pacing is eventually consistent: workers see each other's spend within ~1 s, so a campaign can overspend by up to about one second of its own traffic.
- The stats sink is at-least-once; a crash between the Redis write and the offset commit double-counts one batch. Flink checkpointing is on, but the Kafka sink is not transactional.
- Catalog, traffic and clicks are synthetic; the click model is a simple function of relevance, so the CTR loop is demonstrated, not validated.
- No real LLM embedding model was run here (no API key in the test environment).
- Ads are loaded at start-up; there is no live catalog update or campaign management API.
- The Python request path is the throughput ceiling; the design isolates it (stateless workers, Redis, Kafka) so it could be rewritten without touching the streaming side.
