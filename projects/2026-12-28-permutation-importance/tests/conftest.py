import random
from pathlib import Path

import pytest

from permimp.data import Dataset

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def data_dir() -> Path:
    return DATA


@pytest.fixture
def toy() -> Dataset:
    """y depends on a only; b is a near copy of a; c is noise."""
    rng = random.Random(7)
    X, y = [], []
    for _ in range(300):
        a = rng.gauss(0, 1)
        X.append([a, a + rng.gauss(0, 0.05), rng.gauss(0, 1)])
        y.append(int(a + rng.gauss(0, 0.5) > 0))
    return Dataset(["a", "b", "c"], X, y)
