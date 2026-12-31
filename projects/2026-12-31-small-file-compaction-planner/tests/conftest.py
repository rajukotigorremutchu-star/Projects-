from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from compactplan.manifest import FileEntry
from compactplan.planner import MIB

DATA = Path(__file__).resolve().parent.parent / "data"
AS_OF = datetime(2026, 12, 31, 0, 30, tzinfo=timezone.utc)
OLD = AS_OF - timedelta(days=1)


def mk(path, partition, mib, when=OLD):
    return FileEntry(path, partition, int(mib * MIB), when)


@pytest.fixture
def data_dir():
    return DATA
