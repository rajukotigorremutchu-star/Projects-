"""Write the seeded sample logs data/train.csv and data/test.csv.

Scenario: a retailer emailed a discount code to a random 40% of customers
(treatment=1) and recorded whether each customer ordered within 14 days
(outcome=1). Features:

    recency_days       days since last order, 0-365
    frequency          orders in the last year, 0-30
    tenure_months      months since sign-up, 1-96
    discount_affinity  share of past orders that used a discount, 0-1
    email_opens        marketing emails opened last quarter, 0-12 (no effect on uplift)

Ground truth (not written to the CSVs, available from ``simulate``):

    base logit    = -1.6 + 0.07*frequency - 0.005*recency_days
    effect logit  = 1.4*(discount_affinity - 0.35)
                    - 0.9 if tenure_months > 48 and recency_days < 45   ("sleeping dogs")
    P(order | t)  = sigmoid(base + t * effect)
    true_uplift   = P(order | 1) - P(order | 0)

So customers who like discounts are persuadable, loyal recent customers are
slightly put off by the email, and email_opens is a distractor.
Running this script again rewrites both files byte for byte.
"""

from __future__ import annotations

import csv
import math
import os
import random

HERE = os.path.dirname(os.path.abspath(__file__))
FEATURES = ["recency_days", "frequency", "tenure_months", "discount_affinity", "email_opens"]
TREATED_SHARE = 0.4


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def simulate(n: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        recency = min(365, int(rng.expovariate(1 / 70)))
        frequency = min(30, int(rng.expovariate(1 / 5)))
        tenure = rng.randint(1, 96)
        affinity = round(rng.betavariate(2, 3), 3)
        opens = rng.randint(0, 12)
        base = -1.6 + 0.07 * frequency - 0.005 * recency
        effect = 1.4 * (affinity - 0.35)
        if tenure > 48 and recency < 45:
            effect -= 0.9
        p0, p1 = _sigmoid(base), _sigmoid(base + effect)
        t = 1 if rng.random() < TREATED_SHARE else 0
        y = 1 if rng.random() < (p1 if t else p0) else 0
        rows.append({
            "customer_id": f"c{seed}-{i:05d}",
            "recency_days": recency,
            "frequency": frequency,
            "tenure_months": tenure,
            "discount_affinity": affinity,
            "email_opens": opens,
            "treatment": t,
            "outcome": y,
            "true_uplift": p1 - p0,
        })
    return rows


def write(path: str, rows: list[dict]) -> None:
    cols = ["customer_id", *FEATURES, "treatment", "outcome"]
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    write(os.path.join(HERE, "train.csv"), simulate(4000, seed=11))
    write(os.path.join(HERE, "test.csv"), simulate(2000, seed=23))
    print("wrote data/train.csv (4000 rows) and data/test.csv (2000 rows)")
