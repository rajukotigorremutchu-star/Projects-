"""Regenerate the sample loan-application files (deterministic, seed 7).

baseline.csv: last quarter's scoring inputs.  current.csv: this week's,
with three planted changes:
  * income shifted up ~25% (a pay-data source switched to gross income),
  * channel gains a new value "partner_api",
  * employment_type goes missing far more often.
age, credit_score, loan_amount and region are drawn from the same
distributions in both files.
"""
import csv
import random
from pathlib import Path

HERE = Path(__file__).parent
FIELDS = ["application_id", "age", "income", "credit_score", "loan_amount",
          "channel", "employment_type", "region"]


def make(path: Path, n: int, rng: random.Random, current: bool, start_id: int) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(FIELDS)
        for i in range(n):
            income = rng.lognormvariate(10.8, 0.35) * (1.25 if current else 1.0)
            channels = ["web", "branch", "mobile"] + (["partner_api"] if current else [])
            weights = [5, 2, 3] + ([3] if current else [])
            missing_p = 0.15 if current else 0.02
            employment = "" if rng.random() < missing_p else rng.choice(
                ["salaried", "self_employed", "contract"])
            w.writerow([
                start_id + i,
                min(80, max(18, round(rng.gauss(41, 11)))),
                round(income, 2),
                min(850, max(300, round(rng.gauss(680, 60)))),
                round(rng.uniform(2_000, 40_000), -2),
                rng.choices(channels, weights)[0],
                employment,
                rng.choice(["north", "south", "east", "west"]),
            ])


if __name__ == "__main__":
    make(HERE / "baseline.csv", 400, random.Random(7), current=False, start_id=100000)
    make(HERE / "current.csv", 400, random.Random(8), current=True, start_id=200000)
