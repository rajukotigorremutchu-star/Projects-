import importlib.util
import os

import pytest

from upliftkit.data import Dataset

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")


def _generator():
    spec = importlib.util.spec_from_file_location("upliftkit_sample_generate", os.path.join(DATA, "generate.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="session")
def gen():
    return _generator()


def to_dataset(rows, features):
    return Dataset(
        feature_names=list(features),
        X=[[float(r[f]) for f in features] for r in rows],
        t=[r["treatment"] for r in rows],
        y=[r["outcome"] for r in rows],
    )


@pytest.fixture(scope="session")
def sim(gen):
    train = gen.simulate(3000, seed=101)
    test = gen.simulate(1500, seed=202)
    return {
        "train": to_dataset(train, gen.FEATURES),
        "test": to_dataset(test, gen.FEATURES),
        "true_uplift": [r["true_uplift"] for r in test],
    }
