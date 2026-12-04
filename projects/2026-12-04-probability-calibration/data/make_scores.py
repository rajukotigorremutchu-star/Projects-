"""Regenerate data/scores.csv deterministically.

Simulates an over-confident classifier: the true positive rate given a score
s is sigmoid(0.5 * logit(s) - 0.3), so the model's scores are too extreme and
slightly too high. Run from the project root:

    python data/make_scores.py
"""

import csv
import math
import random
from pathlib import Path

SEED = 20261204
N_CALIB = 600
N_TEST = 600


def main() -> None:
    rng = random.Random(SEED)
    rows = []
    for i in range(N_CALIB + N_TEST):
        z = rng.gauss(0.0, 2.2)  # model logit
        score = 1.0 / (1.0 + math.exp(-z))
        true_p = 1.0 / (1.0 + math.exp(-(0.5 * z - 0.3)))
        label = int(rng.random() < true_p)
        split = "calib" if i < N_CALIB else "test"
        rows.append({"id": i + 1, "score": f"{score:.4f}", "label": label, "split": split})
    out = Path(__file__).with_name("scores.csv")
    with out.open("w", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["id", "score", "label", "split"])
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
