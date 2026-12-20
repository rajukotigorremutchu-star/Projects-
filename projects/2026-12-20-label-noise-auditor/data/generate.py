"""Generate data/tickets.csv: seeded support tickets with known label noise.

Each ticket is built from phrase templates for its true category. Then 8% of
rows get a wrong `label` (biased toward plausible confusions such as
billing <-> account), while `true_label` keeps the real category so the
audit's detection can be measured. Run: python data/generate.py
"""

import csv
import random
from pathlib import Path

SEED = 20261220
N = 600
NOISE = 0.08

PHRASES = {
    "billing": ["I was charged twice this month", "please refund the duplicate charge",
                "my invoice shows the wrong amount", "the card payment failed but money left",
                "cancel the annual plan and refund", "why did the price go up on my bill",
                "need a receipt for the last payment", "VAT is missing on the invoice"],
    "shipping": ["my package has not arrived yet", "tracking number shows no updates",
                 "the courier left the parcel at the wrong address", "delivery is a week late",
                 "box arrived damaged and items broken", "can I change the delivery address",
                 "order shipped to the old address", "parcel stuck in customs"],
    "technical": ["the app crashes when I open settings", "error 500 when uploading a file",
                  "page loads forever on the dashboard", "sync stopped working after the update",
                  "export button does nothing on Safari", "notifications are not showing up",
                  "the API returns a timeout", "dark mode breaks the layout"],
    "account": ["I cannot reset my password", "please change the email on my account",
                "two factor code never arrives", "how do I delete my account",
                "my username is locked after failed logins", "merge my two accounts",
                "update the name on my profile", "login link expired immediately"],
}
FILLERS = ["", "", "Hi team,", "Hello,", "Urgent:", "Quick question:"]
TAILS = ["", "", "Thanks.", "Please help asap.", "This is the second time I ask.", "Order 4821."]
CONFUSIONS = {"billing": ["account", "account", "shipping", "technical"],
              "shipping": ["billing", "technical", "account"],
              "technical": ["account", "account", "shipping", "billing"],
              "account": ["technical", "technical", "billing", "shipping"]}


def make(rng: random.Random):
    rows = []
    cats = sorted(PHRASES)
    weights = [0.30, 0.25, 0.28, 0.17]  # imbalanced on purpose
    for i in range(N):
        cat = rng.choices(cats, weights)[0]
        parts = [rng.choice(FILLERS), rng.choice(PHRASES[cat])]
        if rng.random() < 0.4:
            parts.append(rng.choice(PHRASES[cat]).lower())
        if rng.random() < 0.15:  # cross-topic sentence makes some rows truly ambiguous
            parts.append(rng.choice(PHRASES[rng.choice(cats)]).lower())
        parts.append(rng.choice(TAILS))
        text = " ".join(p for p in parts if p)
        label = rng.choice(CONFUSIONS[cat]) if rng.random() < NOISE else cat
        rows.append({"ticket_id": f"T{i + 1:04d}", "text": text, "label": label, "true_label": cat})
    return rows


def main():
    rows = make(random.Random(SEED))
    out = Path(__file__).with_name("tickets.csv")
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["ticket_id", "text", "label", "true_label"])
        w.writeheader()
        w.writerows(rows)
    noisy = sum(r["label"] != r["true_label"] for r in rows)
    print(f"wrote {len(rows)} rows to {out} ({noisy} mislabeled)")


if __name__ == "__main__":
    main()
