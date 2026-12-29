from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

SAMPLE = (
    "# Backups\n\nWe back up nightly. Retention is 30 days.\n\n"
    "## Restore\n\n- Stop the app.\n- Run restore.sh with the snapshot id.\n\n"
    "Then verify checksums! Done?\n"
)


@pytest.fixture
def sample_text():
    return SAMPLE


@pytest.fixture
def data_dir():
    return ROOT / "data"
