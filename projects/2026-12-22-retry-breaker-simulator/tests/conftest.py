from pathlib import Path

import pytest

from retrysim.simulate import Phase, Scenario

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def data_dir():
    return DATA


@pytest.fixture
def small_scenario():
    return Scenario(
        duration=30, rate=40, capacity=60, timeout=1.0, seed=3, outage_end=20,
        phases=(Phase(0, 10, 0.0), Phase(10, 20, 1.0, latency=0.01), Phase(20, 30, 0.0)),
    )
