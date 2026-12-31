"""Write the sample manifests (seeded, so reruns produce identical files).

Table ``events`` partitioned by day; the plan is made as of 2026-12-31T00:30Z.

  dt=2026-12-24  healthy: four ~128 MiB files and one lone 20 MiB file
  dt=2026-12-25  streaming trickle: 60 files of 1-6 MiB
  dt=2026-12-26  mixed: three large files plus 12 files of 8-40 MiB
  dt=2026-12-27  worst case: 200 files of 0.1-1 MiB
  dt=2026-12-28  30 files of 10-30 MiB
  dt=2026-12-29  25 files of 2-10 MiB and one empty (0-byte) file
  dt=2026-12-30  hot: 40 files of 1-3 MiB, last write 20 minutes before as-of

manifest_later.csv is the same table a little later, after other writers ran:
  - events/dt=2026-12-27/part-00007.parquet was deleted
  - events/dt=2026-12-25/part-00003.parquet was rewritten (new size and time)
  - events/dt=2026-12-28/part-00030.parquet was appended
"""

import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

MIB = 1024 * 1024
HERE = Path(__file__).parent
BASE = datetime(2026, 12, 30, 0, 0, tzinfo=timezone.utc)


def files(rng, day, sizes_mib, last_write):
    out = []
    count = len(sizes_mib)
    for i, size in enumerate(sizes_mib):
        # spread writes over the hour before last_write, newest last
        when = last_write - timedelta(minutes=(count - 1 - i) * 60 / max(count, 1))
        out.append({
            "path": f"events/dt={day}/part-{i:05d}.parquet",
            "partition": f"dt={day}",
            "size_bytes": int(size * MIB),
            "modified_at": when.replace(microsecond=0).isoformat(),
        })
    return out


def build():
    rng = random.Random(20261231)
    u = lambda lo, hi, n: [round(rng.uniform(lo, hi), 3) for _ in range(n)]
    rows = []
    rows += files(rng, "2026-12-24", [127.5, 128.2, 126.9, 128.0, 20.0], BASE - timedelta(days=5))
    rows += files(rng, "2026-12-25", u(1, 6, 60), BASE - timedelta(days=4))
    rows += files(rng, "2026-12-26", [130.1, 125.4, 118.0] + u(8, 40, 12), BASE - timedelta(days=3))
    rows += files(rng, "2026-12-27", u(0.1, 1, 200), BASE - timedelta(days=2))
    rows += files(rng, "2026-12-28", u(10, 30, 30), BASE - timedelta(days=1))
    rows += files(rng, "2026-12-29", u(2, 10, 25) + [0], BASE)
    rows += files(rng, "2026-12-30", u(1, 3, 40), BASE + timedelta(hours=24, minutes=10))
    return rows


def later(rows):
    out = [dict(r) for r in rows if r["path"] != "events/dt=2026-12-27/part-00007.parquet"]
    for r in out:
        if r["path"] == "events/dt=2026-12-25/part-00003.parquet":
            r["size_bytes"] = 9 * MIB
            r["modified_at"] = "2026-12-31T00:41:00+00:00"
    out.append({
        "path": "events/dt=2026-12-28/part-00030.parquet",
        "partition": "dt=2026-12-28",
        "size_bytes": 12 * MIB,
        "modified_at": "2026-12-31T00:45:00+00:00",
    })
    return out


def write(name, rows):
    with open(HERE / name, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["path", "partition", "size_bytes", "modified_at"],
                                lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    rows = build()
    write("manifest.csv", rows)
    write("manifest_later.csv", later(rows))
