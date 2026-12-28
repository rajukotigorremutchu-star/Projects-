"""Generate the seeded subscription-churn sample used in the README.

Scenario: a subscription service wants a churn model. The export it was
given has a leak in it.

    tenure_months     months as a customer (1-72)
    monthly_charges   current plan price (40-100)
    total_charges     tenure_months * monthly_charges with billing noise;
                      strongly correlated with tenure_months, so the two
                      stand in for each other
    support_calls     support contacts in the last 90 days (Poisson-ish)
    month_to_month    1 if on a monthly contract, else 0
    survey_score      a satisfaction survey that, by construction, has no
                      effect on churn (pure noise column)
    refund_issued     1 if a refund was paid. Refunds are mostly paid *after*
                      a customer cancels, so in a historical export this
                      column is a near copy of the label: target leakage.

Ground truth: churn log-odds = -1.2 - 0.045 * tenure + 0.025 * (monthly - 70)
+ 0.45 * support_calls + 1.1 * month_to_month. survey_score is ignored.
refund_issued = 1 for 95% of churners and 2% of non-churners.

Run ``python data/generate.py`` from the project folder to rewrite
train.csv (3000 rows) and test.csv (1500 rows).
"""

from __future__ import annotations

import csv
import math
import random
from pathlib import Path

COLUMNS = ["tenure_months", "monthly_charges", "total_charges", "support_calls",
           "month_to_month", "survey_score", "refund_issued", "churned"]


def _poisson(rng: random.Random, lam: float) -> int:
    k, p, limit = 0, 1.0, math.exp(-lam)
    while True:
        p *= rng.random()
        if p <= limit:
            return k
        k += 1


def make_rows(n: int, seed: int) -> list[list]:
    rng = random.Random(seed)
    rows = []
    for _ in range(n):
        tenure = rng.randint(1, 72)
        monthly = round(rng.uniform(40, 100), 2)
        total = round(tenure * monthly * rng.uniform(0.9, 1.1), 2)
        calls = _poisson(rng, 1.5)
        m2m = int(rng.random() < 0.5)
        survey = rng.randint(1, 10)
        logit = -1.2 - 0.045 * tenure + 0.025 * (monthly - 70) + 0.45 * calls + 1.1 * m2m
        churned = int(rng.random() < 1 / (1 + math.exp(-logit)))
        refund = int(rng.random() < (0.95 if churned else 0.02))
        rows.append([tenure, monthly, total, calls, m2m, survey, refund, churned])
    return rows


def write(path: Path, rows: list[list]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(COLUMNS)
        w.writerows(rows)


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    write(here / "train.csv", make_rows(3000, seed=20261228))
    write(here / "test.csv", make_rows(1500, seed=20261229))
