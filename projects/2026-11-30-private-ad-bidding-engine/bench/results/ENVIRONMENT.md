Runs recorded 2026-11-30.

- Host: cloud VM, 4 vCPU Intel Xeon @ 2.10 GHz, 16 GB RAM, Linux 6.18, Docker 29.9
- Python 3.13 (benchmarks and load generator on the host), Python 3.12 in the API image
- Stack: `WORKERS=4 docker compose up -d` (Kafka, Flink JM+TM with the SQL job running, Redis, stats sink, API)
- Catalog: 2,000 synthetic ads, 384-dim hashing embedder; traffic: 5,000 distinct pages, 50,000 users, 70% consent
- Everything, including the load generator (2 client processes), shares the same 4 vCPUs

Commands:
  python bench/engine_bench.py --procs {1,4} --requests 20000 [--store redis --redis redis://localhost:6379/2]
  python bench/loadgen.py --qps {400..1200} --duration 60 --procs 2
