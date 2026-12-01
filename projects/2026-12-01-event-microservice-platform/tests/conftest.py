from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from eventplane.testgen import REFERENCE_NOW

NOW = REFERENCE_NOW


def make_event(i: int = 1, **over):
    e = {"event_id": f"evt_{i:08d}", "tenant_id": "acme", "event_type": "order.created",
         "occurred_at": (NOW - timedelta(seconds=30)).isoformat(), "payload": {"user_id": f"u{i}"}}
    e.update(over)
    return e


def _docker_ok() -> bool:
    if os.environ.get("SKIP_DOCKER"):
        return False
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=10).returncode == 0
    except Exception:
        return False


def _spark_ok() -> bool:
    try:
        import pyspark  # noqa: F401
    except ImportError:
        return False
    return shutil.which("java") is not None


DOCKER_OK = _docker_ok()
SPARK_OK = _spark_ok()


def pytest_collection_modifyitems(config, items):
    skip_docker = pytest.mark.skip(reason="Docker daemon not available")
    skip_spark = pytest.mark.skip(reason="pyspark or java not available")
    for item in items:
        if "docker" in item.keywords and not DOCKER_OK:
            item.add_marker(skip_docker)
        if "spark" in item.keywords and not SPARK_OK:
            item.add_marker(skip_spark)


@pytest.fixture(scope="session")
def pg_dsn():
    from testcontainers.community.postgres import PostgresContainer
    with PostgresContainer("postgres:16-alpine", username="ep", password="ep", dbname="eventplane",
                           driver=None) as pg:
        yield pg.get_connection_url()


@pytest.fixture(scope="session")
def mongo_uri():
    from testcontainers.community.mongodb import MongoDbContainer
    with MongoDbContainer("mongo:7.0") as m:
        yield m.get_connection_url()


@pytest.fixture(scope="session")
def spark():
    from eventplane.spark_jobs.common import spark_session
    s = spark_session("eventplane-tests", "local[2]")
    s.sparkContext.setLogLevel("ERROR")
    yield s
    s.stop()


def fixed_clock():
    return NOW


__all__ = ["make_event", "NOW", "fixed_clock", "datetime", "timezone"]
