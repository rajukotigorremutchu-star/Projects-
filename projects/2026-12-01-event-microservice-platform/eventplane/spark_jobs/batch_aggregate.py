"""Spark batch: recompute rollups from every landing segment, write Parquet and
MongoDB, and reconcile the event count against PostgreSQL.

    python -m eventplane.spark_jobs.batch_aggregate --landing var/landing --warehouse var/warehouse \
        [--pg-dsn postgresql://...] [--report out.json]

The batch result is authoritative: it overwrites the streaming job's window counts
(source="batch"), which also repairs windows whose late events missed the stream watermark.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import time

from .common import EVENT_SCHEMA, daily_rollups, dedupe, spark_session, windowed_counts

log = logging.getLogger(__name__)


def run(spark, landing: str, warehouse: str | None = None, mongo_uri: str | None = None,
        mongo_db: str = "eventplane", pg_dsn: str | None = None) -> dict:
    started = time.time()
    raw = spark.read.schema(EVENT_SCHEMA).json(os.path.join(landing, "events"))
    raw_rows = raw.count()
    events = dedupe(raw).cache()
    distinct_events = events.count()
    windows = windowed_counts(events).cache()
    daily = daily_rollups(events).cache()
    report: dict = {"landing_rows": raw_rows, "distinct_events": distinct_events,
                    "duplicates_dropped": raw_rows - distinct_events,
                    "windows": windows.count(), "daily_rows": daily.count()}
    if warehouse:
        daily.write.mode("overwrite").partitionBy("day").parquet(os.path.join(warehouse, "daily_rollups"))
        windows.write.mode("overwrite").parquet(os.path.join(warehouse, "window_counts"))
    if mongo_uri:
        from pymongo import MongoClient

        from ..readmodel import ensure_indexes, write_daily, write_windows
        with MongoClient(mongo_uri) as client:
            db = client[mongo_db]
            ensure_indexes(db)
            report["mongo_windows_upserted"] = write_windows(db, (r.asDict() for r in windows.toLocalIterator()), "batch")
            report["mongo_daily_upserted"] = write_daily(db, (r.asDict() for r in daily.toLocalIterator()))
    if pg_dsn:
        import psycopg
        with psycopg.connect(pg_dsn) as con:
            pg_count = con.execute("SELECT count(*) FROM events").fetchone()[0]
            exported = con.execute("SELECT coalesce(sum(exported), 0) FROM export_checkpoints").fetchone()[0]
        report["postgres_events"] = pg_count
        report["exported_rows"] = int(exported)
        report["reconciled"] = pg_count == distinct_events
    report["seconds"] = round(time.time() - started, 1)
    return report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--landing", default=os.environ.get("LANDING_DIR", "var/landing"))
    p.add_argument("--warehouse", default="var/warehouse")
    p.add_argument("--mongo-uri", default=os.environ.get("MONGO_URI"))
    p.add_argument("--mongo-db", default=os.environ.get("MONGO_DB", "eventplane"))
    p.add_argument("--pg-dsn", default=os.environ.get("PG_DSN"))
    p.add_argument("--master", default=os.environ.get("SPARK_MASTER", "local[2]"))
    p.add_argument("--report")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    spark = spark_session("eventplane-batch", args.master)
    spark.sparkContext.setLogLevel("WARN")
    report = run(spark, args.landing, args.warehouse, args.mongo_uri, args.mongo_db, args.pg_dsn)
    print(json.dumps(report, indent=2))
    if args.report:
        with open(args.report, "w") as f:
            json.dump(report, f, indent=2)
    return 0 if report.get("reconciled", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
