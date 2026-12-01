#!/usr/bin/env bash
# Reproduces every run in bench/results/. Needs PostgreSQL (container "ep-pg") and
# MongoDB running, the tenants created (bench/seed_tenants.sh), and this directory's parent on PYTHONPATH.
#   docker run -d --name ep-pg -e POSTGRES_USER=ep -e POSTGRES_PASSWORD=ep -e POSTGRES_DB=eventplane \
#       -p 5432:5432 postgres:16-alpine -c max_connections=200
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH=$PWD
OUT=bench/results
DUR=${DUR:-60}
mkdir -p "$OUT"

start_rest() {  # own process group so chaos can SIGKILL master + workers together
  setsid python -m eventplane serve-rest --workers 3 --port 8080 > /tmp/ep-rest.log 2>&1 &
  echo $! > /tmp/ep-rest.pid
  until curl -sf localhost:8080/healthz > /dev/null; do sleep 0.5; done
}
stop_rest() { pkill -f "eventplane serve-rest" || true; sleep 3; }
start_grpc() {
  for i in 1 2 3; do setsid python -m eventplane serve-grpc --port 50051 > /tmp/ep-grpc$i.log 2>&1 & echo $! >> /tmp/ep-grpc.pids; done
  sleep 4
}
stop_grpc() { for p in $(cat /tmp/ep-grpc.pids); do kill -- -"$p" 2>/dev/null || true; done; rm -f /tmp/ep-grpc.pids; sleep 2; }

LG="python bench/loadgen.py --procs 2 --ramp 3"

# 1. REST at 1,000 and 10,000 requests in flight
start_rest
$LG --protocol rest --concurrency 1000  --duration "$DUR" --label rest_c1000  --out $OUT/rest_c1000.json
$LG --protocol rest --concurrency 10000 --duration "$DUR" --label rest_c10000 --out $OUT/rest_c10000.json

# 2. PostgreSQL crash (SIGKILL) 20 s into a 10,000-in-flight run, restarted immediately
$LG --protocol rest --concurrency 10000 --duration "$DUR" --label chaos_postgres_sigkill \
    --chaos-at 20 --chaos-cmd "docker kill -s KILL ep-pg && docker start ep-pg" --out $OUT/chaos_postgres_sigkill.json
stop_rest

# 3. API crash: SIGKILL the REST master and all workers 20 s in, restart after 2 s
start_rest
$LG --protocol rest --concurrency 10000 --duration "$DUR" --label chaos_api_sigkill \
    --chaos-at 20 --chaos-cmd "bash bench/chaos_kill_api.sh" \
    --out $OUT/chaos_api_sigkill.json
stop_rest

# 4. gRPC at 10,000 in flight (3 server processes sharing the port via SO_REUSEPORT)
start_grpc
$LG --protocol grpc --target localhost:50051 --concurrency 10000 --duration "$DUR" --label grpc_c10000 --out $OUT/grpc_c10000.json
stop_grpc

# 5. Downstream: export everything to the landing zone and reconcile with Spark batch
python -m eventplane export --once --landing var/landing
python -m eventplane.spark_jobs.batch_aggregate --landing var/landing --warehouse var/warehouse \
    --pg-dsn "${PG_DSN:-postgresql://ep:ep@localhost:5432/eventplane}" --report $OUT/spark_batch_reconcile.json
