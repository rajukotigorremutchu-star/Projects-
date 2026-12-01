# eventplane — distributed event and microservice platform (REST + gRPC, PostgreSQL + MongoDB, Spark batch and streaming, AI-assisted tests)

## Problem
Many services need to publish business events ("order paid", "cart updated") and many consumers need counts and rollups of them. The hard parts are not the endpoints. They are: never acknowledging an event that is not durably stored, accepting retries without double-counting, keeping thousands of concurrent producers from turning into thousands of tiny database commits, and getting events from the transactional database to the analytics side without gaps or duplicates in the results.

eventplane is a small but complete version of that platform: decoupled ingest and query services over REST and gRPC, PostgreSQL as the system of record, a gap-free outbox relay, Spark Structured Streaming and Spark batch aggregation, MongoDB as the read model, and a contract test suite that can be extended with test cases written by Claude.

## Architecture
```
 producers ──REST (FastAPI)──┐                      ┌── GET /v1/events/{id}  (PostgreSQL)
           ──gRPC (grpc.aio)─┤                      │
                             ▼                      │
            validate (one shared parser) + tenant check (cached, FK-backed)
                             │
            group commit: concurrent requests share one multi-row INSERT
            ... ON CONFLICT (event_id) DO NOTHING; ack only after COMMIT
                             │
                             ▼
             PostgreSQL 16: tenants, events (jsonb payload, txid xid8), export_checkpoints
                             │  outbox relay: (txid, seq) cursor below pg_snapshot_xmin
                             ▼
             landing/events/*.jsonl  (fsync + atomic rename, then checkpoint)
                 │                                   │
     Spark Structured Streaming                Spark batch (authoritative)
     watermark + dropDuplicatesWithinWatermark dedupe on event_id, daily rollups,
     1-min windows, update mode, foreachBatch  Parquet warehouse, reconcile vs PostgreSQL
                 │                                   │
                 └──────────► MongoDB read model ◄───┘
                              window_counts, daily_rollups (idempotent upserts)
                                       │
                 GET /v1/tenants/{t}/windows, /daily  ·  gRPC QueryService.GetWindowCounts
```
The ingest services never talk to Spark or MongoDB, and the Spark jobs never talk to the ingest services. The only coupling is the landing zone, so either side can be scaled, redeployed or replayed on its own.

| Module | What it does |
|---|---|
| `eventplane/models.py` | Strict event parser (ids, tenant, dotted event type, RFC 3339 time within -7 d/+5 min, ≤16 KB JSON object payload) and the matching JSON Schema. |
| `eventplane/batcher.py` | `GroupCommitBatcher`: queues events from concurrent requests, commits up to 2,000 per INSERT, up to 4 commits in flight, backpressure (503 / RESOURCE_EXHAUSTED) instead of unbounded queues. A failed commit fails every waiter, so nothing is acknowledged unless it is stored. |
| `eventplane/core.py` | Transport-independent ingest logic shared by REST and gRPC. |
| `eventplane/store.py` | PostgreSQL schema and `PgEventStore` (asyncpg, `unnest` multi-row insert, idempotent on `event_id`); in-memory twin for unit tests. |
| `eventplane/rest_api.py` | FastAPI service: publish one / batch, read back, tenants, window counts, daily rollups, metrics. |
| `eventplane/grpc_server.py`, `rpc/eventplane.proto` | `IngestService` (Publish, PublishBatch) and `QueryService` (GetEvent, GetWindowCounts). |
| `eventplane/exporter.py` | Outbox relay to the landing zone, gap-free under concurrent transactions (see Design decisions). |
| `eventplane/spark_jobs/` | `stream_aggregate.py` (Structured Streaming → MongoDB), `batch_aggregate.py` (recompute, Parquet, MongoDB, reconciliation), shared aggregation code in `common.py`. |
| `eventplane/readmodel.py` | MongoDB documents with deterministic ids, so stream replays and batch recomputes overwrite instead of adding. |
| `eventplane/testgen.py` | AI-assisted test generation (see below). |
| `bench/` | Load generator with a built-in data-loss check, chaos scripts, and the recorded results. |

## Setup
```
pip install -r requirements-dev.txt          # Python 3.10+; Spark jobs need Java 17 or 21
docker compose up -d --build                 # PostgreSQL, MongoDB, REST :8080, gRPC :50051, relay, Spark streaming
docker compose --profile batch run --rm spark-batch   # batch recompute + reconciliation report
```
The compose stack was brought up in this environment and checked end to end: a batch of 25 events posted to REST appeared in the MongoDB read model through the relay and the Spark streaming job within half a minute, and the batch job reported `"reconciled": true`. Behind a TLS-intercepting proxy, pass the CA as a build secret: `docker build --secret id=pip_ca,src=ca.crt .`

## Usage
```
curl -s localhost:8080/v1/events -d '{"event_id":"evt_0001abcd","tenant_id":"acme","event_type":"order.created",
  "occurred_at":"2026-12-01T12:00:00Z","payload":{"user_id":"u1","amount_cents":1999}}'
# {"event_id":"evt_0001abcd","status":"created"}   201; the same id again → 200 "duplicate"
curl -s localhost:8080/v1/events/batch -d '{"events":[...]}'      # per-event created/duplicate/rejected
curl -s "localhost:8080/v1/tenants/acme/windows?event_type=order.created"
curl -s localhost:8080/metrics                                    # group-commit batch sizes, commit latency, in-flight

python -m eventplane serve-rest --workers 3          # or serve-grpc (run several; SO_REUSEPORT)
python -m eventplane export                          # relay loop (--once to drain and exit)
python -m eventplane.spark_jobs.stream_aggregate     # --once = availableNow trigger
python -m eventplane.spark_jobs.batch_aggregate --pg-dsn postgresql://ep:ep@localhost:5432/eventplane
```
Status codes: 201 stored, 200 duplicate (already stored), 422 invalid (with the failing field), 413 batch too large, 503 not stored (retry with the same `event_id`; `Retry-After: 1`). gRPC uses `UNAVAILABLE` and `RESOURCE_EXHAUSTED` for the last case.

## AI-assisted test generation
`python -m eventplane gen-tests --backend {schema,claude}` writes contract cases (request body, expected valid/invalid, expected error field, rationale) to `tests/generated/cases.json`, and `tests/test_generated_cases.py` replays every case against the validator and the REST API.

- `schema` derives boundary values from the JSON Schema and limits (min/max lengths, size limits, time bounds, wrong types, unknown fields). Deterministic, no network.
- `claude` sends the schema and rules to Claude (`claude-opus-5-5`) and asks for adversarial cases; structured outputs (`output_config.format` with a JSON Schema) guarantee a parseable reply, and server-side refusal fallbacks are enabled. Use `--merge` to add them to the existing suite.
- Generated cases are never trusted blindly. `triage` runs each one through the real validator: cases that agree are accepted; cases that disagree go to `tests/generated/needs_review.json`, because either the generator guessed wrong or it found a real gap. A person decides which.

What actually happened here: the committed suite is 39 cases from the `schema` backend. Generating them exposed one real bug, through the `event_id_trailing_newline` case: the validator used `re.match(r"^...$")`, and Python's `$` also matches before a trailing newline, so `"evt_0000001\n"` was accepted as an id. The fix was `fullmatch` (made before the suite was committed, so no failing run is recorded). **The `claude` backend was not run in this environment (no Anthropic API credentials).** Its request building, parsing, stop-reason handling and triage are tested with a fake client, so it is verified to be wired correctly but no model-generated cases are in the suite yet.

## Tests
```
python -m pytest -q        # 130 tests: 120 unit/API/gRPC/generated + 10 on real PostgreSQL, MongoDB and Spark
SKIP_DOCKER=1 python -m pytest -q   # without Docker: 120 passed, 10 skipped
```
- Unit: validator, group-commit batcher (shared commits, failed commit acks nothing, in-batch duplicates, backpressure, flush on close), REST and gRPC services on an in-memory store.
- Generated: 39 contract cases × (validator + REST API), plus tests of the generator and triage.
- PostgreSQL (Testcontainers): idempotent inserts, overlapping concurrent batches, the tenant foreign key, segment export and checkpointing, **a transaction that inserts first but commits last is still exported** (the bug a `seq > last` cursor has), and crash-before-checkpoint re-export with dedupe.
- MongoDB (Testcontainers): upserts overwrite rather than add (replayed micro-batches, batch overrides stream), async query filters.
- Spark (local): JSON payload handling, windowed counts and dedupe, daily rollups, batch report, and a streaming test that restarts from its checkpoint and checks that window state carries over and a re-exported duplicate is not counted.
- End to end: REST and gRPC ingest → PostgreSQL → relay → Spark streaming → MongoDB → query, then Spark batch reconciles 40/40 with PostgreSQL.

## Performance and data loss: claim vs measured
**Target claim:** "sustaining 10,000+ concurrent requests with zero data loss."
**Measured:** 10,000 requests in flight at once, sustained for 60 seconds, over both REST and gRPC, with zero acknowledged events lost, including runs where PostgreSQL or the API was killed with SIGKILL mid-run. Throughput at that concurrency was about 6,500 to 7,500 events/second on one 4 vCPU VM. Every number below comes from `bench/results/`.

| Run (60 s, 10,000 in flight unless noted) | Acked events | Throughput | p50 | p99 | Retries | Acked but missing (lost) |
|---|---|---|---|---|---|---|
| REST, 1,000 in flight | 517,407 | 8,642 ev/s | 108 ms | 236 ms | 0 | **0** |
| REST | 413,911 | 6,816 ev/s | 1.40 s | 2.89 s | 0 | **0** |
| gRPC (3 server processes) | 392,128 | 6,518 ev/s | 1.49 s | 2.38 s | 0 | **0** |
| REST, PostgreSQL SIGKILLed at 20 s and restarted | 410,860 | 6,809 ev/s | 1.26 s | 8.02 s | 38,536 (503s while the DB was down) | **0** |
| REST, all API processes SIGKILLed at 20 s, restarted after 2 s | 447,168 | 7,415 ev/s | 1.21 s | 4.95 s | 20,052 (dropped connections) | **0** |

How the zero-loss check works (`bench/loadgen.py`): every event has a unique id; the client records every id the server acknowledged (201/200 or gRPC CREATED/DUPLICATE); after the run it bulk-loads those ids into PostgreSQL and counts the ones missing from `events`. In every run that count was 0, no event was left unacknowledged after retries, and the rows stored for the run equalled the acknowledged count exactly, so retries after a crash produced no duplicates.

Downstream, the relay exported all 2,630,895 events from these runs to 133 landing segments. The Spark batch job counted 2,630,895 distinct events and reconciled exactly with PostgreSQL (`spark_batch_reconcile.json`, 36 s), and the Spark streaming job, run once over the same segments, wrote window counts to MongoDB that sum to exactly 2,630,895 (`spark_stream_once.json`, 22 s).

How to read this:
- "Concurrent" means requests in flight at the same moment (the load generator reports the peak it observed: 10,000), not requests per second. At 10,000 in flight the latency is mostly queueing: by Little's law, 10,000 in flight ÷ ~7,000 ev/s ≈ 1.4 s per request. At 1,000 in flight the same system answers in about 110 ms at a higher rate, so 10,000 in flight is past the point where adding concurrency adds throughput on this machine.
- The machine is shared: PostgreSQL, MongoDB, three API processes and two load-generator processes all run on the same 4 vCPUs. The ceiling here is CPU, not the design. Scaling out means more API replicas (they share nothing but PostgreSQL) and a bigger database host; that is an expectation, not something measured.
- "Zero data loss" here means zero acknowledged events lost. It relies on PostgreSQL with `fsync=on` and `synchronous_commit=on` on one node; a disk or host failure needs replication (for example synchronous standby), which is not set up here.
- Each request carries one event. The batch endpoint (`/v1/events/batch`, `PublishBatch`) amortises HTTP overhead further; it was tested but not benchmarked.

## Design decisions
- **Ack after commit, with group commit.** A request returns only after the transaction holding its events has committed. To make that affordable, concurrent requests are merged into one multi-row INSERT (in an early 10,000-in-flight run, `/metrics` showed 92 events per commit on average and batches up to the 2,000 cap), so the cost of an fsync is shared. When the queue passes a limit, new requests get 503 rather than waiting without bound.
- **Idempotency key, not exactly-once delivery.** `event_id` is the primary key and inserts use `ON CONFLICT DO NOTHING`, so clients can retry anything that was not acknowledged. The first write wins; a retry with a different payload is reported as a duplicate.
- **Gap-free outbox cursor.** Identity values are assigned at insert time, not commit time, so a cursor on `seq` alone skips rows from a slow transaction that commits after a faster one was exported. Each row stores `pg_current_xact_id()`, and the relay reads only rows whose transaction id is below `pg_snapshot_xmin(pg_current_snapshot())`, i.e. transactions that have all finished. A test holds a transaction open to prove the row is not skipped.
- **At-least-once relay, exactly-once results.** Segments are fsynced and renamed before the checkpoint moves; a crash in between re-exports rows into a differently named file. Both Spark jobs deduplicate on `event_id`.
- **Idempotent read model.** Streaming runs in update mode, so every micro-batch carries the full current count of each window it touched, and the sink `$set`s it under a deterministic `_id`. Replaying a micro-batch after a crash writes the same numbers again.
- **Lambda-style correction.** The streaming job uses a 10-minute watermark; events later than that are dropped from the stream's windows. The batch job recomputes from the full landing zone and overwrites those windows (`source: "batch"`), and it checks its total against PostgreSQL.
- **One validator for both transports.** gRPC messages are converted to the same dict shape REST receives and go through the same parser, and the generated contract cases are replayed against both the validator and the REST API.
- **Relational where it matters, documents where it is read.** Tenants and events are relational with a foreign key and transactional writes; aggregates are documents shaped for the query API.
- **gRPC server tuning found under load.** Above roughly 3,000 concurrent calls, clients got `CANCELLED` errors. gRPC core keeps calls the Python server has not picked up yet in a pending queue (1,000 soft / 3,000 hard limit by default) and cancels older ones. Raising `grpc.server.max_pending_requests` and its hard limit removed the errors (0 in the 10,000-in-flight run); backpressure is enforced by the batcher instead.

## Limitations
- Single node for everything; no PostgreSQL replication, so durability covers process and database crashes, not loss of the disk.
- The Claude test-generation backend was not run here (no API credentials); only schema-derived cases are committed.
- Throughput was measured with the load generator on the same 4 vCPUs as the services. No multi-node numbers.
- The streaming job's MongoDB sink collects each micro-batch's aggregated rows on the driver. That is fine for window counts (about a thousand rows per micro-batch here) but would need `foreachPartition` writes for high-cardinality keys.
- No authentication or per-tenant rate limits on the APIs.
- The landing zone is a local directory; in production it would be object storage (S3/GCS) or Kafka, which the Spark jobs can read with a source change.
