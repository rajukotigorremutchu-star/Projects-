#!/usr/bin/env bash
# SIGKILL every REST API process (master and workers), wait, start a fresh server.
# Used by run_all.sh as a --chaos-cmd. Prints what it killed so the run log shows it happened.
cd "$(dirname "$0")/.."
masters=$(pgrep -f "eventplane serve-rest" | tr '\n' ' ')
workers=$(for m in $masters; do pgrep -P "$m"; done | tr '\n' ' ')
echo "[chaos] SIGKILL api master(s): $masters workers: $workers" >&2
kill -9 $masters $workers
sleep "${DOWNTIME:-2}"
setsid python -m eventplane serve-rest --workers 3 --port 8080 > /tmp/ep-rest.log 2>&1 < /dev/null &
echo $! > /tmp/ep-rest.pid
echo "[chaos] restarted api pid $!" >&2
