-- Flink SQL job: privacy-safe streaming aggregates over the bid engine's event stream.
--   ad-events (Kafka, JSON)  ->  campaign-stats  (per campaign, 10 s tumbling windows)
--                            ->  segment-stats   (per coarse segment, 1 min windows, k-anonymous)
-- Submitted by the flink-sql-job service in docker-compose.yml.

SET 'pipeline.name' = 'bidengine-campaign-stats';
SET 'table.exec.source.idle-timeout' = '5 s';
SET 'execution.checkpointing.interval' = '10 s';

CREATE TABLE ad_events (
  `type`      STRING,
  ts          BIGINT,
  request_id  STRING,
  campaign_id STRING,
  ad_id       STRING,
  user_key    STRING,
  segment     STRING,
  price_cpm   DOUBLE,
  event_time AS TO_TIMESTAMP_LTZ(ts, 3),
  WATERMARK FOR event_time AS event_time - INTERVAL '2' SECOND
) WITH (
  'connector' = 'kafka',
  'topic' = 'ad-events',
  'properties.bootstrap.servers' = 'kafka:9092',
  'properties.group.id' = 'flink-campaign-stats',
  'scan.startup.mode' = 'earliest-offset',
  'format' = 'json',
  'json.ignore-parse-errors' = 'true'
);

CREATE TABLE campaign_stats (
  campaign_id  STRING,
  window_start TIMESTAMP(3),
  window_end   TIMESTAMP(3),
  wins         BIGINT,
  impressions  BIGINT,
  clicks       BIGINT,
  spend        DOUBLE
) WITH (
  'connector' = 'kafka',
  'topic' = 'campaign-stats',
  'properties.bootstrap.servers' = 'kafka:9092',
  'format' = 'json'
);

-- Segment report: only released when a window/segment covers at least 20 distinct
-- pseudonymous users (k-anonymity, k = 20); smaller groups are suppressed.
CREATE TABLE segment_stats (
  segment      STRING,
  window_start TIMESTAMP(3),
  window_end   TIMESTAMP(3),
  users        BIGINT,
  impressions  BIGINT,
  clicks       BIGINT
) WITH (
  'connector' = 'kafka',
  'topic' = 'segment-stats',
  'properties.bootstrap.servers' = 'kafka:9092',
  'format' = 'json'
);

EXECUTE STATEMENT SET
BEGIN
  INSERT INTO campaign_stats
  SELECT campaign_id, window_start, window_end,
         COUNT(*) FILTER (WHERE `type` = 'win'),
         COUNT(*) FILTER (WHERE `type` = 'impression'),
         COUNT(*) FILTER (WHERE `type` = 'click'),
         COALESCE(SUM(price_cpm) FILTER (WHERE `type` = 'win'), 0) / 1000.0
  FROM TABLE(TUMBLE(TABLE ad_events, DESCRIPTOR(event_time), INTERVAL '10' SECOND))
  WHERE campaign_id IS NOT NULL
  GROUP BY campaign_id, window_start, window_end;

  INSERT INTO segment_stats
  SELECT segment, window_start, window_end,
         COUNT(DISTINCT user_key),
         COUNT(*) FILTER (WHERE `type` = 'impression'),
         COUNT(*) FILTER (WHERE `type` = 'click')
  FROM TABLE(TUMBLE(TABLE ad_events, DESCRIPTOR(event_time), INTERVAL '1' MINUTE))
  WHERE user_key IS NOT NULL
  GROUP BY segment, window_start, window_end
  HAVING COUNT(DISTINCT user_key) >= 20;
END;
