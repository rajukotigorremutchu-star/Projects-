# Projects

Daily portfolio projects across data engineering, software engineering, and AI/ML.

| Date | Project | Area |
|------|---------|------|
| 2026-10-26 | [SCD Type 2 Snapshot Pipeline (DuckDB)](projects/2026-10-26-scd2-snapshot-pipeline/) | Data engineering |
| 2026-10-27 | [Webhook Delivery Service (FastAPI, retries, HMAC signing)](projects/2026-10-27-webhook-delivery-service/) | Software engineering |
| 2026-10-28 | [Appointment No-Show Prediction (temporal split, leakage tests)](projects/2026-10-28-appointment-noshow-model/) | Machine learning |
| 2026-10-29 | [Late-Event Sessionizer (DuckDB, watermarks, dedup)](projects/2026-10-29-late-event-sessionizer/) | Data engineering |
| 2026-10-30 | [ratelimitkit (rate-limiting algorithms, SQLite store, ASGI middleware)](projects/2026-10-30-ratelimitkit/) | Software engineering |
| 2026-10-31 | [Incident Triage Assistant (BM25 RAG over runbooks, mock + optional LLM)](projects/2026-10-31-incident-triage-assistant/) | AI applications |
| 2026-11-01 | [Ticket Triage Service (ETL + scikit-learn + FastAPI)](projects/2026-11-01-ticket-triage-service/) | Data + software + ML |
| 2026-11-02 | [Event Sessionization with Watermarks (late data, dedup, idempotent SQLite)](projects/2026-11-02-event-sessionization-watermarks/) | Data engineering |
| 2026-11-03 | [Feature Flag Service (FastAPI, sticky rollouts, A/B splits)](projects/2026-11-03-feature-flag-service/) | Software engineering |
| 2026-11-04 | [Demand Forecast Benchmark (leakage-safe time-series ML, scikit-learn)](projects/2026-11-04-demand-forecast-benchmark/) | Machine learning |
| 2026-11-05 | [Incremental Clickstream Sessionizer (DuckDB, late data, Parquet)](projects/2026-11-05-clickstream-sessionizer/) | Data engineering |
| 2026-11-06 | [Rate Limiter Middleware (FastAPI, 4 algorithms, trace simulator)](projects/2026-11-06-rate-limiter-middleware/) | Software engineering |
| 2026-11-07 | [Runbook Q&A Assistant (RAG, citations, abstention, offline mode)](projects/2026-11-07-runbook-qa-assistant/) | AI applications |
| 2026-11-08 | [Logwatch: log anomaly triage (DuckDB + IsolationForest + FastAPI)](projects/2026-11-08-logwatch-anomaly-triage/) | Data + software + ML |
| 2026-11-09 | [tablediff — checksum-bisection table reconciler (DuckDB)](projects/2026-11-09-tablediff-reconciler/) | Data engineering |
| 2026-11-10 | [Rate Limiter Middleware (FastAPI, 4 algorithms, simulation)](projects/2026-11-10-rate-limiter-middleware/) | Software engineering |
| 2026-11-30 | [contractcheck — CSV data contract checker (stdlib only)](projects/2026-11-30-data-contract-checker/) | Data engineering |
| 2026-11-30 | [jsonguard — parse, repair and validate LLM JSON output (stdlib only)](projects/2026-11-30-llm-json-guard/) | AI applications |
| 2026-11-30 | [bidengine — privacy-preserving real-time ad bidding with contextual relevance (Kafka, Flink, Redis, embeddings, Testcontainers)](projects/2026-11-30-private-ad-bidding-engine/) | Data + software + AI |
| 2026-12-01 | [eventplane — distributed event and microservice platform (REST + gRPC, group commit, PostgreSQL + MongoDB, Spark batch and streaming, AI-assisted test generation)](projects/2026-12-01-event-microservice-platform/) | Data + software + AI |
| 2026-12-01 | [driftwatch — feature drift monitor for model inputs (PSI, KS, missingness; stdlib only)](projects/2026-12-01-feature-drift-monitor/) | Machine learning |
| 2026-12-02 | [cronspec — cron expression parser, next-run planner and crontab linter (stdlib only)](projects/2026-12-02-cron-schedule-planner/) | Software engineering |
| 2026-12-02 | [Payments Agent — Claude tool calling over a mock payments API (FastAPI, MCP server, Postgres, Redis, guardrails, human approval, 50-question eval)](projects/2026-12-02-payments-agent/) | AI applications |
| 2026-12-03 | [dedupkit — record deduplication with blocking, fuzzy matching and union-find clustering (stdlib only)](projects/2026-12-03-record-dedup-linker/) | Data engineering |
| 2026-12-04 | [calibkit — probability calibration diagnostics with Platt, isotonic and histogram-binning calibrators (stdlib only)](projects/2026-12-04-probability-calibration/) | Machine learning |
| 2026-12-05 | [redactkit — reversible PII redaction for LLM prompts with checksum-validated detectors and placeholder restore (stdlib only)](projects/2026-12-05-llm-pii-redactor/) | AI applications |
| 2026-12-06 | [depsolve — SemVer range parser and backtracking dependency resolver with lockfile preference and conflict explanations (stdlib only)](projects/2026-12-06-semver-dependency-resolver/) | Software engineering |
| 2026-12-07 | [cdcmerge — apply CDC change logs to table snapshots with LSN ordering, tombstones and anomaly reporting (stdlib only)](projects/2026-12-07-cdc-change-merger/) | Data engineering |
| 2026-12-08 | [rankeval — offline ranking evaluation (P@k, Recall@k, MAP, MRR, nDCG) with paired bootstrap CIs and randomization tests (stdlib only)](projects/2026-12-08-ranking-metrics-evaluator/) | Machine learning |
| 2026-12-09 | [ctxpack — fit system prompts, chat history and retrieved documents into an LLM token budget with truncation, near-duplicate filtering and per-item reasons (stdlib only)](projects/2026-12-09-llm-context-packer/) | AI applications |
| 2026-12-10 | [linepatch — Myers line diff, unified diff writer/parser and patch applier with offset search, already-applied detection and all-or-nothing writes (stdlib only)](projects/2026-12-10-line-diff-patcher/) | Software engineering |
| 2026-12-11 | [schemaevo — infer schemas from JSON Lines and check backward/forward/full compatibility between versions with a rule table, line-numbered rejects and CI exit codes (stdlib only)](projects/2026-12-11-jsonl-schema-evolution/) | Data engineering |
| 2026-12-12 | [conformkit — split conformal prediction intervals and sets (absolute and normalized residuals, LAC, APS, randomized APS) with per-group coverage diagnostics (stdlib only)](projects/2026-12-12-conformal-prediction/) | Machine learning |
| 2026-12-13 | [citecheck — check RAG answers sentence by sentence against the sources they cite, with support scores, number and negation mismatch checks, invalid and missing citation detection and CI exit codes (stdlib only)](projects/2026-12-13-rag-citation-checker/) | AI applications |
| 2026-12-14 | [dagrun — incremental task-graph runner with content-hash staleness, early cutoff, cycle detection, parallel levels and critical path (stdlib only)](projects/2026-12-14-incremental-task-runner/) | Software engineering |
| 2026-12-15 | [winagg — event-time tumbling and hopping window aggregation with watermarks, allowed lateness, late updates and a dropped-event side output (stdlib only)](projects/2026-12-15-event-time-windowing/) | Data engineering |
| 2026-12-16 | [threshtune — pick a classifier's decision threshold by expected cost, F-beta, precision floor or FPR cap, with bootstrap stability intervals, per-group metrics and holdout evaluation (stdlib only)](projects/2026-12-16-decision-threshold-tuner/) | Machine learning |
| 2026-12-17 | [injectscan — flag prompt-injection attempts in untrusted text (retrieved docs, tool output) with obfuscation normalization (zero-width, confusables, Unicode tag smuggling, base64), explainable rule findings, noisy-OR scoring and a quarantine wrapper (stdlib only)](projects/2026-12-17-prompt-injection-scanner/) | AI applications |
| 2026-12-18 | [hashring — compare key-placement strategies (modulo, weighted vnode ring, weighted rendezvous, jump hash) on your node list and keys: load balance vs. fair share, keys moved on node add/remove vs. the fair-share minimum, replica overlap and a CI gate (stdlib only)](projects/2026-12-18-consistent-hash-ring/) | Software engineering |
| 2026-12-19 | [sketchprof — profile CSV partitions with mergeable sketches (HyperLogLog distinct counts, Count-Min heavy hitters, KLL quantiles), merge saved states without re-reading data, and measure sketch error against exact stats with a CI gate (stdlib only)](projects/2026-12-19-sketch-column-profiler/) | Data engineering |
| 2026-12-20 | [labelaudit — find likely mislabeled rows in a text dataset with confident learning: out-of-fold Naive Bayes probabilities, per-class thresholds, a calibrated confident joint, per-class noise estimates, a ranked review list with suggested labels and a CI gate (stdlib only)](projects/2026-12-20-label-noise-auditor/) | Machine learning |
| 2026-12-21 | [semcache — semantic response cache for LLM calls: exact and similarity layers, number/quoted-string/negation reuse guards, namespaces, TTL and LRU, plus a labeled-log replay that counts false hits and sweeps thresholds with a CI gate (stdlib only)](projects/2026-12-21-llm-semantic-cache/) | AI applications |
| 2026-12-22 | [retrysim — simulate retry policies (immediate, exponential, full and decorrelated jitter), retry budgets and circuit breakers against outage scenarios with a deterministic discrete-event model: success rate, load amplification, peak load vs. capacity, p99 latency, recovery time and CI gates (stdlib only)](projects/2026-12-22-retry-breaker-simulator/) | Software engineering |
| 2026-12-23 | [freshwatch — freshness, completeness and volume SLA monitor for partitioned pipeline tables: missing, empty, late and robust-z volume checks, root-cause attribution through overlapping upstream partition windows (failing vs. blocked), blast radius, as-of replay and CI exit codes (stdlib only)](projects/2026-12-23-freshness-sla-monitor/) | Data engineering |
| 2026-12-24 | [upliftkit — uplift modeling for randomized campaigns: T-learner, S-learner and reweighted class-transformation models, Qini and uplift curves with tie handling, oracle-normalized Qini, decile tables of observed vs. predicted uplift, targeting-policy gain and a CI gate (stdlib only)](projects/2026-12-24-uplift-model-evaluator/) | Machine learning |
| 2026-12-26 | [walkv — key-value store on a CRC32-checksummed write-ahead log: atomic multi-key batches, crash recovery that truncates torn tails and tells them apart from mid-log corruption (strict mode refuses to drop data), snapshot compaction, and a fault-injection harness that cuts the log at every byte, flips bits and crashes mid-compaction (stdlib only)](projects/2026-12-26-wal-kv-store/) | Software engineering |
