import os

import pytest

from walkv.crash import load_workload

DATA = os.path.join(os.path.dirname(__file__), "..", "data")


@pytest.fixture
def workload_path():
    return os.path.join(DATA, "workload.jsonl")


@pytest.fixture
def workload(workload_path):
    return load_workload(workload_path)
