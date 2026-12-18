from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def keys():
    return [f"key:{i}" for i in range(4000)]


@pytest.fixture
def nodes():
    return {"n1": 1.0, "n2": 1.0, "n3": 1.0, "n4": 1.0}


@pytest.fixture
def data_dir():
    return DATA
