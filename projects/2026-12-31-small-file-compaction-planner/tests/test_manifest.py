import csv
from datetime import timezone

import pytest

from compactplan.manifest import ManifestError, by_partition, load_manifest, parse_time


def write(tmp_path, rows, header=("path", "partition", "size_bytes", "modified_at")):
    p = tmp_path / "m.csv"
    with open(p, "w", newline="") as h:
        w = csv.writer(h)
        w.writerow(header)
        w.writerows(rows)
    return str(p)


def test_loads_sample(data_dir):
    entries = load_manifest(str(data_dir / "manifest.csv"))
    assert len(entries) == 376
    groups = by_partition(entries)
    assert list(groups) == sorted(groups)
    assert len(groups["dt=2026-12-27"]) == 200


def test_naive_and_z_times_are_utc():
    assert parse_time("2026-12-31T00:00:00").tzinfo == timezone.utc
    assert parse_time("2026-12-31T00:00:00Z") == parse_time("2026-12-31T01:00:00+01:00")


@pytest.mark.parametrize("row, message", [
    (["a", "p", "x", "2026-12-31T00:00:00"], ":2: size_bytes 'x'"),
    (["a", "p", "-1", "2026-12-31T00:00:00"], ":2: negative"),
    (["a", "p", "1", "yesterday"], ":2: modified_at"),
    (["", "p", "1", "2026-12-31T00:00:00"], ":2: empty path"),
])
def test_bad_rows_name_the_line(tmp_path, row, message):
    with pytest.raises(ManifestError, match=message):
        load_manifest(write(tmp_path, [row]))


def test_duplicate_path_points_at_first_line(tmp_path):
    rows = [["a", "p", "1", "2026-12-31T00:00:00"]] * 2
    with pytest.raises(ManifestError, match=r":3: duplicate path 'a' \(first on line 2\)"):
        load_manifest(write(tmp_path, rows))


def test_missing_column(tmp_path):
    with pytest.raises(ManifestError, match="missing column"):
        load_manifest(write(tmp_path, [], header=("path", "size_bytes")))
