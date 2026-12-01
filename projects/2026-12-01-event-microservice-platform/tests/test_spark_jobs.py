"""Spark aggregation logic and the streaming job, on a local SparkSession."""
import json
from datetime import datetime, timedelta, timezone

import pytest

pytestmark = pytest.mark.spark

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def row(i, minute, etype="order.created", tenant="acme", user=None, sec=0):
    ts = T0 + timedelta(minutes=minute, seconds=sec)
    return {"event_id": f"evt_{i:08d}", "tenant_id": tenant, "event_type": etype,
            "occurred_at": ts.isoformat(), "received_at": ts.isoformat(), "seq": i,
            "payload": {"user_id": user or f"u{i % 3}"}}


def write_segment(root, name, rows):
    d = root / "events"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text("".join(json.dumps(r) + "\n" for r in rows))


def load(spark, root):
    from eventplane.spark_jobs.common import EVENT_SCHEMA
    return spark.read.schema(EVENT_SCHEMA).json(str(root / "events"))


def test_payload_object_is_read_as_json_text(spark, tmp_path):
    write_segment(tmp_path, "a.jsonl", [row(1, 0)])
    [r] = load(spark, tmp_path).collect()
    assert json.loads(r.payload) == {"user_id": "u1"}


def test_windowed_counts_and_dedupe(spark, tmp_path):
    from eventplane.spark_jobs.common import dedupe, windowed_counts
    rows = [row(i, 0, sec=i) for i in range(5)] + [row(5, 1), row(6, 1, "order.paid")]
    write_segment(tmp_path, "a.jsonl", rows)
    write_segment(tmp_path, "b.jsonl", rows[:3])  # re-exported duplicates
    df = load(spark, tmp_path)
    assert df.count() == 10
    out = {(r.event_type, r.window_start.minute): r["count"] for r in windowed_counts(dedupe(df)).collect()}
    assert out == {("order.created", 0): 5, ("order.created", 1): 1, ("order.paid", 1): 1}


def test_daily_rollups(spark, tmp_path):
    from eventplane.spark_jobs.common import daily_rollups
    rows = [row(1, 0, user="a"), row(2, 5, user="a"), row(3, 10, user="b"),
            row(4, 60 * 24, user="c")]  # next day
    write_segment(tmp_path, "a.jsonl", rows)
    out = {str(r.day): (r.events, r.distinct_users) for r in daily_rollups(load(spark, tmp_path)).collect()}
    assert out == {"2026-12-01": (3, 2), "2026-12-02": (1, 1)}


def test_batch_job_report(spark, tmp_path):
    from eventplane.spark_jobs.batch_aggregate import run
    write_segment(tmp_path, "a.jsonl", [row(i, i % 2) for i in range(8)])
    write_segment(tmp_path, "b.jsonl", [row(i, i % 2) for i in range(4)])
    report = run(spark, str(tmp_path), warehouse=str(tmp_path / "wh"))
    assert report["landing_rows"] == 12 and report["distinct_events"] == 8 and report["duplicates_dropped"] == 4
    assert (tmp_path / "wh" / "daily_rollups").exists()


def test_streaming_job_is_stateful_and_deduplicates(spark, tmp_path):
    from eventplane.spark_jobs.stream_aggregate import build_query
    landing, ckpt = tmp_path / "landing", tmp_path / "ckpt"
    emitted: list[dict] = []

    def sink(batch, batch_id):
        emitted.extend(r.asDict() for r in batch.collect())

    def run_once():
        build_query(spark, str(landing), str(ckpt), sink, once=True).awaitTermination()

    def latest():
        state = {}
        for r in emitted:  # later micro-batches overwrite, exactly like the Mongo $set sink
            state[(r["event_type"], r["window_start"].minute)] = r["count"]
        return state

    write_segment(landing, "part-1.jsonl", [row(i, 0) for i in range(4)])
    run_once()
    assert latest() == {("order.created", 0): 4}
    # new segment: more events for the same window, a duplicate of an old one, and a new window
    write_segment(landing, "part-2.jsonl", [row(4, 0), row(5, 0), row(1, 0), row(6, 1)])
    emitted.clear()
    run_once()  # restarts from the checkpoint: only the new file is read, state carries over
    assert latest() == {("order.created", 0): 6, ("order.created", 1): 1}
