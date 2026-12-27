from pathlib import Path

import pytest

from joinaudit.keys import collect_keys

DATA = Path(__file__).resolve().parent.parent / "data"


def side(keys, name="s", col="id"):
    """Build a KeyColumn from a list of raw key values (None -> missing value)."""
    rows = [{col: k} if k is not None else {} for k in keys]
    return collect_keys(rows, [col], name=name)


@pytest.fixture
def data_dir():
    return DATA
