"""Write data/scores.csv: held-out scores of three churn models on the same rows.

Scenario (seeded, deterministic):
  * 3000 customers, about 20% churned (label = 1).
  * model_v1   the current production model.
  * model_v2   a retrained candidate that sees one extra real signal, so it
               should beat v1.
  * model_lite a distilled model that drops part of v1's inputs to run
               cheaper; it should be a little worse than v1, not much.
All three share most of their signal (they are scored on the same
customers), which is why paired tests are used to compare them.

Run from the project folder: python data/generate.py
"""

import csv
import math
import random
from pathlib import Path

ROWS = 3000
SEED = 20270101


def sigmoid(x: float) -> float:
    return 1 / (1 + math.exp(-x))


def main() -> None:
    rng = random.Random(SEED)
    out = Path(__file__).with_name("scores.csv")
    with out.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["customer_id", "label", "model_v1", "model_v2", "model_lite"])
        for i in range(ROWS):
            base = rng.gauss(0, 1)      # signal every model sees
            extra = rng.gauss(0, 1)     # signal only v2 sees
            detail = rng.gauss(0, 1)    # part of v1's inputs that lite drops
            logit = -1.9 + 1.3 * base + 0.7 * extra + 0.35 * detail
            label = 1 if rng.random() < sigmoid(logit) else 0
            v1 = sigmoid(-1.6 + 1.3 * base + 0.35 * detail + rng.gauss(0, 0.5))
            v2 = sigmoid(-1.8 + 1.3 * base + 0.7 * extra + 0.35 * detail + rng.gauss(0, 0.5))
            lite = sigmoid(-1.6 + 1.3 * base + 0.2 * detail + rng.gauss(0, 0.5))
            writer.writerow([f"c{i:05d}", label, f"{v1:.4f}", f"{v2:.4f}", f"{lite:.4f}"])
    print(f"wrote {ROWS} rows to {out}")


if __name__ == "__main__":
    main()
