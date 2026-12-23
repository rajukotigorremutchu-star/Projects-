import csv

import pytest


@pytest.fixture
def write_loads(tmp_path):
    def _write(rows, name="loads.csv"):
        path = tmp_path / name
        with path.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["table", "partition", "loaded_at", "row_count"])
            w.writerows(rows)
        return str(path)

    return _write
