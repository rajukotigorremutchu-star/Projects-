FROM flink:1.20.1-scala_2.12-java17
# Kafka SQL connector for Flink 1.20
ADD --chown=flink:flink https://repo1.maven.org/maven2/org/apache/flink/flink-sql-connector-kafka/3.3.0-1.20/flink-sql-connector-kafka-3.3.0-1.20.jar /opt/flink/lib/
COPY campaign_stats.sql /opt/sql/campaign_stats.sql
