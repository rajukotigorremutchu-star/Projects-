import shutil
from pathlib import Path

import pytest

DATA = Path(__file__).resolve().parent.parent / "data"


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    """A fresh copy of the sample pipeline, so runs never touch data/."""
    for name in ("raw", "scripts"):
        shutil.copytree(DATA / name, tmp_path / name)
    for name in ("tasks.json", "cyclic.json"):
        shutil.copy(DATA / name, tmp_path / name)
    return tmp_path
