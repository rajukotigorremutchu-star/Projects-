"""Write data/loads.csv: a deterministic load log for data/catalog.json.

Scenario as of 2026-12-23T09:00Z:
  * raw_orders lost hour 2026-12-22T05 (ingestion outage), so stg_orders,
    fct_revenue and rpt_daily_kpis have no 2026-12-22 partition either;
  * fct_revenue 2026-12-19 is also missing although its inputs were fine
    (its own job failed), so fct_revenue is a root problem of its own;
  * raw_payments 2026-12-21T14 arrived 2h40m late;
  * stg_orders 2026-12-20 was reloaded once (backfill);
  * dim_customers 2026-12-22 wrote about half its usual rows.
Run from the project folder: python data/generate.py
"""

import csv
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

AS_OF = datetime(2026, 12, 23, 9, tzinfo=timezone.utc)
rng = random.Random(20261223)
rows = []


def emit(table, key, loaded_at, count):
    if loaded_at <= AS_OF:
        rows.append((table, key, loaded_at.strftime("%Y-%m-%dT%H:%M:%SZ"), count))


def hourly(table, base, skip=(), late=None):
    start = datetime(2026, 12, 16, tzinfo=timezone.utc)
    while start + timedelta(hours=1) <= AS_OF:
        key = start.strftime("%Y-%m-%dT%H")
        if key not in skip:
            delay = timedelta(minutes=rng.randint(8, 35))
            if late and key in late:
                delay = late[key]
            emit(table, key, start + timedelta(hours=1) + delay, base + rng.randint(-60, 60))
        start += timedelta(hours=1)


def daily(table, since, until, base, delay_h, skip=(), counts=None, reload=()):
    day = since
    while day <= until:
        key = day.strftime("%Y-%m-%d")
        if key not in skip:
            loaded = day + timedelta(days=1, hours=delay_h, minutes=rng.randint(0, 40))
            count = (counts or {}).get(key, base + rng.randint(-base // 50, base // 50))
            emit(table, key, loaded, count)
            if key in reload:
                emit(table, key, loaded + timedelta(hours=5), count + rng.randint(1, 30))
        day += timedelta(days=1)


d = lambda m, dd: datetime(2026, m, dd, tzinfo=timezone.utc)  # noqa: E731

hourly("raw_orders", 1200, skip={"2026-12-22T05"})
hourly("raw_payments", 900, late={"2026-12-21T14": timedelta(hours=3, minutes=40)})
daily("fx_rates", d(12, 9), d(12, 22), 160, 2)
daily("dim_customers", d(12, 9), d(12, 22), 48000, 1, counts={"2026-12-22": 23950})
daily("stg_orders", d(12, 16), d(12, 21), 28800, 2, reload={"2026-12-20"})
daily("fct_revenue", d(12, 16), d(12, 21), 27500, 4, skip={"2026-12-19"})
daily("rpt_daily_kpis", d(12, 16), d(12, 21), 30, 6)

rows.sort(key=lambda r: (r[2], r[0], r[1]))
out = Path(__file__).with_name("loads.csv")
with out.open("w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["table", "partition", "loaded_at", "row_count"])
    w.writerows(rows)
print(f"wrote {len(rows)} loads to {out}")
