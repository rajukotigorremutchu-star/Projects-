"""Shared Spark schema and aggregation logic (pure DataFrame -> DataFrame, so it is
unit-tested with batch DataFrames and reused unchanged by the streaming job)."""
from __future__ import annotations

from pyspark.sql import DataFrame, SparkSession
from pyspark.sql import functions as F
from pyspark.sql.types import LongType, StringType, StructField, StructType, TimestampType

# payload is declared as a string: Spark's JSON reader keeps a nested object as its raw JSON text.
EVENT_SCHEMA = StructType([
    StructField("event_id", StringType(), False),
    StructField("tenant_id", StringType(), False),
    StructField("event_type", StringType(), False),
    StructField("occurred_at", TimestampType(), False),
    StructField("received_at", TimestampType(), True),
    StructField("seq", LongType(), True),
    StructField("payload", StringType(), True),
])


def spark_session(app_name: str, master: str = "local[2]") -> SparkSession:
    return (SparkSession.builder.appName(app_name).master(master)
            .config("spark.ui.enabled", "false")
            .config("spark.sql.session.timeZone", "UTC")
            .config("spark.sql.shuffle.partitions", "4")
            .config("spark.driver.memory", "1g")
            .getOrCreate())


def windowed_counts(events: DataFrame, window: str = "1 minute") -> DataFrame:
    """Counts per tenant, event type and tumbling window."""
    return (events.groupBy(F.window("occurred_at", window).alias("w"), "tenant_id", "event_type")
            .agg(F.count(F.lit(1)).alias("count"))
            .select("tenant_id", "event_type", F.col("w.start").alias("window_start"),
                    F.col("w.end").alias("window_end"), "count"))


def daily_rollups(events: DataFrame) -> DataFrame:
    """Per tenant, event type and UTC day: events, distinct users (payload.user_id), first/last seen."""
    user = F.get_json_object("payload", "$.user_id")
    return (events.withColumn("day", F.to_date("occurred_at"))
            .groupBy("tenant_id", "event_type", "day")
            .agg(F.count(F.lit(1)).alias("events"),
                 F.countDistinct(user).alias("distinct_users"),
                 F.min("occurred_at").alias("first_seen"),
                 F.max("occurred_at").alias("last_seen")))


def dedupe(events: DataFrame) -> DataFrame:
    """The outbox is at-least-once; event_id makes the results exactly-once."""
    return events.dropDuplicates(["event_id"])
