"""Regenerate the sample data: python data/make_data.py (seeded, deterministic).

Simulates a fraud model's scores for card transactions in two channels. The
score is a noisy, deliberately *uncalibrated* function of the true label, and
the "online" channel is harder (positives score lower), so one global
threshold serves the channels differently.
"""

import csv
import math
import random
from pathlib import Path


def make_rows(n: int, rng: random.Random) -> list[dict]:
    rows = []
    for _ in range(n):
        channel = "online" if rng.random() < 0.4 else "in_store"
        base_rate = 0.12 if channel == "online" else 0.06
        label = 1 if rng.random() < base_rate else 0
        shift = 1.6 if channel == "online" else 2.4
        logit = rng.gauss(-1.5 + (shift if label else 0.0), 1.0)
        score = 1 / (1 + math.exp(-0.7 * logit))  # squashed: not calibrated
        rows.append({"score": f"{score:.4f}", "label": label, "channel": channel})
    return rows


def write(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["score", "label", "channel"])
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    here = Path(__file__).parent
    rng = random.Random(20261216)
    write(here / "validation.csv", make_rows(1500, rng))
    write(here / "test.csv", make_rows(1500, rng))
