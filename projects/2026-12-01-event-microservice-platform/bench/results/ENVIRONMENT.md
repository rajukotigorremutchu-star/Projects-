Runs recorded 2026-12-01.

- Host: one cloud VM, 4 vCPU Intel Xeon @ 2.10 GHz, 16 GB RAM, Linux 6.18
- Python 3.13 (services and load generator), Java 21 + PySpark 4.0.1 (Spark local[2])
- PostgreSQL 16 (postgres:16-alpine container, fsync=on, synchronous_commit=on, max_connections=200), MongoDB 7.0 container
- REST: `serve-rest --workers 3` (uvicorn + uvloop); gRPC: 3 `serve-grpc` processes sharing port 50051 via SO_REUSEPORT
- Group commit: up to 2,000 events per INSERT, 2 ms max wait, 4 commits in flight per process, pool of 8 connections per process
- Load generator: 2 client processes, closed loop, 60 s per run, every event unique, retries with the same event_id
- Everything (PostgreSQL, MongoDB, API processes, load generator) shares the same 4 vCPUs
- Kernel: net.core.somaxconn=65535, open-file limit 20,000

Reproduce: `bash bench/seed_tenants.sh && bash bench/run_all.sh` (see the script header).
chaos_api_sigkill.json was re-run on its own with bench/chaos_kill_api.sh: the first version of the chaos
command in run_all.sh did not actually kill the server (0 errors seen by clients), so that result was discarded.
