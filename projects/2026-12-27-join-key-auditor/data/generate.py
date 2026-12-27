"""Write the sample customers/orders CSVs (seeded, so output is identical every run).

Scenario: an orders extract is joined to a customer dimension on customer_id.
Problems planted on purpose:
  * customer 17 appears twice in the dimension (a botched SCD load), so the
    join is N:1 instead of 1:1 and every order of 17 is duplicated;
  * customer 5 is a wholesale account with 30 orders (skew);
  * 6 orders have a blank customer_id (null keys);
  * 3 orders reference customer 999, which does not exist (true orphans);
  * some order keys were written by a different system: '0023' (zero
    padded), ' 12' (leading space) and '31.0' (float formatting);
  * customers 38-40 have no orders (right-only keys, expected).
"""

import csv
import random
from pathlib import Path

HERE = Path(__file__).parent


def main() -> None:
    rng = random.Random(27)
    regions = ["north", "south", "east", "west"]
    customers = [(str(i), f"customer_{i:02d}", rng.choice(regions)) for i in range(1, 41)]
    customers.insert(17, ("17", "customer_17", "east"))  # duplicate dimension row

    order_keys = []
    order_keys += ["5"] * 30
    order_keys += [str(rng.randint(1, 37)) for _ in range(152)]
    order_keys += [""] * 6
    order_keys += ["999"] * 3
    order_keys += ["0023"] * 4 + [" 12"] * 3 + ["31.0"] * 2
    rng.shuffle(order_keys)

    with open(HERE / "customers.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["customer_id", "name", "region"])
        w.writerows(customers)

    with open(HERE / "orders.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["order_id", "customer_id", "amount"])
        for n, key in enumerate(order_keys, start=1):
            w.writerow([f"O{n:04d}", key, f"{rng.uniform(5, 500):.2f}"])


if __name__ == "__main__":
    main()
