"""Regenerate the sample order partitions: python data/generate.py

Deterministic (seeded); two daily partitions with skewed countries, repeat
customers, log-normal amounts, a mostly-null coupon column and a few
malformed amounts so the profile has something to find.
"""

import csv
import random
from pathlib import Path

COUNTRIES = ["US", "IN", "GB", "DE", "FR", "BR", "CA", "JP", "AU", "MX", "ES", "NL"]
WEIGHTS = [30, 22, 10, 8, 7, 6, 5, 4, 3, 2, 2, 1]


def write_partition(path: Path, day: str, rng: random.Random, start_id: int, rows: int) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "day", "customer_id", "country", "amount", "items", "coupon"])
        for i in range(rows):
            customer = f"C{int(rng.paretovariate(1.1) * 10) % 900:04d}"
            amount = f"{rng.lognormvariate(3.2, 0.8):.2f}"
            if rng.random() < 0.004:
                amount = rng.choice(["", "n/a", "-"])
            coupon = rng.choice(["WELCOME10", "FREESHIP", "VIP20"]) if rng.random() < 0.08 else ""
            w.writerow([
                f"O{start_id + i:06d}", day, customer,
                rng.choices(COUNTRIES, WEIGHTS)[0], amount,
                min(1 + int(rng.expovariate(0.6)), 12), coupon,
            ])


if __name__ == "__main__":
    here = Path(__file__).parent
    rng = random.Random(20261219)
    write_partition(here / "orders_2026-12-17.csv", "2026-12-17", rng, 1, 1500)
    write_partition(here / "orders_2026-12-18.csv", "2026-12-18", rng, 1501, 1500)
