"""Seeded generator for the bundled sample data.

regression.csv: heteroscedastic noise. The point model is the true mean, noise
sd is 0.5 in segment "calm" (x < 5) and 2.0 in segment "noisy" (x >= 5), and
``sigma`` is an imperfect difficulty estimate (a linear guess in x).

classification.csv: three classes. True probabilities are softmax(logits); the
model reports softmax(1.3 * logits), i.e. it is over-confident. Rows in group
"hard" have logits shrunk towards zero, so the true label is less predictable.

Run from the project root:  python data/make_data.py
"""

import csv
import math
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent


def softmax(z):
    m = max(z)
    e = [math.exp(v - m) for v in z]
    s = sum(e)
    return [v / s for v in e]


def make_regression(rng, n=1000):
    rows = []
    for i in range(n):
        x = rng.uniform(0, 10)
        segment = "calm" if x < 5 else "noisy"
        sd = 0.5 if segment == "calm" else 2.0
        pred = 2.0 * x + 1.0
        y = pred + rng.gauss(0, sd)
        sigma = 0.3 + 0.2 * x
        rows.append({"id": i, "x": round(x, 4), "pred": round(pred, 4), "sigma": round(sigma, 4),
                     "y": round(y, 4), "segment": segment, "split": "calib" if i % 2 == 0 else "test"})
    return rows


def make_classification(rng, n=1200):
    labels = ["a", "b", "c"]
    rows = []
    for i in range(n):
        group = "hard" if rng.random() < 0.3 else "easy"
        scale = 1.2 if group == "hard" else 3.0
        logits = [rng.gauss(0, 1) * scale for _ in labels]
        true_p = softmax(logits)
        model_p = softmax([1.3 * v for v in logits])
        label = rng.choices(labels, weights=true_p)[0]
        rounded = [round(p, 6) for p in model_p[:-1]]
        rounded.append(round(1.0 - sum(rounded), 6))
        row = {"id": i}
        row.update({f"p_{k}": v for k, v in zip(labels, rounded)})
        row.update({"label": label, "group": group, "split": "calib" if i % 2 == 0 else "test"})
        rows.append(row)
    return rows


def write(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    write(HERE / "regression.csv", make_regression(random.Random(12)))
    write(HERE / "classification.csv", make_classification(random.Random(1212)))
