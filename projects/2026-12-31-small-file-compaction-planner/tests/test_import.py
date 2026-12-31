import compactplan
from compactplan import manifest, planner, report, staleness, cli  # noqa: F401


def test_version():
    assert compactplan.__version__ == "0.1.0"
