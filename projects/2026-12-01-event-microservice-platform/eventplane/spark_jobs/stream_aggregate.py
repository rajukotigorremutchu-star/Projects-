"""Spark Structured Streaming: landing segments -> 1-minute windowed counts -> MongoDB.

    python -m eventplane.spark_jobs.stream_aggregate --landing var/landing --checkpoint var/checkpoints/stream
    (add --once to process what is there now and exit; used by tests and the e2e check)

Duplicates (from outbox re-export) are dropped within the watermark before counting.
Output mode is update: each micro-batch emits the full current count of every window
it touched, and the sink $set-s that value, so replaying a micro-batch after a crash
writes the same numbers again instead of adding to them.
"""
from __future__ import annotations

import argparse
import logging
import os

from pyspark.sql import DataFrame

from .common import EVENT_SCHEMA, spark_session, windowed_counts

log = logging.getLogger(__name__)


def build_query(spark, landing: str, checkpoint: str, sink, *, watermark: str = "10 minutes",
                window: str = "1 minute", once: bool = False, trigger_seconds: int = 5,
                max_files_per_trigger: int = 50):
    events = (spark.readStream.schema(EVENT_SCHEMA)
              .option("maxFilesPerTrigger", max_files_per_trigger)
              .json(os.path.join(landing, "events")))
    deduped = events.withWatermark("occurred_at", watermark).dropDuplicatesWithinWatermark(["event_id"])
    counts = windowed_counts(deduped, window)
    writer = (counts.writeStream.outputMode("update")
              .option("checkpointLocation", checkpoint)
              .foreachBatch(sink))
    writer = writer.trigger(availableNow=True) if once else writer.trigger(processingTime=f"{trigger_seconds} seconds")
    return writer.start()


def mongo_sink(mongo_uri: str, mongo_db: str):
    def sink(batch: DataFrame, batch_id: int) -> None:
        from pymongo import MongoClient

        from ..readmodel import ensure_indexes, write_windows
        rows = [r.asDict() for r in batch.collect()]  # aggregated rows: small
        if not rows:
            return
        with MongoClient(mongo_uri) as client:
            db = client[mongo_db]
            ensure_indexes(db)
            n = write_windows(db, rows, source="stream")
        log.info("micro-batch %d: upserted %d windows", batch_id, n)
    return sink


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--landing", default=os.environ.get("LANDING_DIR", "var/landing"))
    p.add_argument("--checkpoint", default="var/checkpoints/stream")
    p.add_argument("--mongo-uri", default=os.environ.get("MONGO_URI", "mongodb://localhost:27017"))
    p.add_argument("--mongo-db", default=os.environ.get("MONGO_DB", "eventplane"))
    p.add_argument("--master", default=os.environ.get("SPARK_MASTER", "local[2]"))
    p.add_argument("--once", action="store_true", help="process available files, then exit")
    args = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    spark = spark_session("eventplane-stream", args.master)
    spark.sparkContext.setLogLevel("WARN")
    q = build_query(spark, args.landing, args.checkpoint, mongo_sink(args.mongo_uri, args.mongo_db), once=args.once)
    q.awaitTermination()


if __name__ == "__main__":
    main()
