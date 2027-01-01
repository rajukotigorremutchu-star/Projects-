from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def sample_csv() -> str:
    return str(ROOT / "data" / "scores.csv")


@pytest.fixture
def write_csv(tmp_path):
    def _write(text: str, name: str = "in.csv") -> str:
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        return str(path)
    return _write
