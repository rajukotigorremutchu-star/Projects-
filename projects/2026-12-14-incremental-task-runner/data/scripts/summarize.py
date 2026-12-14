"""Revenue per region from build/clean.csv, joined to managers; write build/summary.json."""
import csv
import json

managers = {r["region"]: r["manager"] for r in csv.DictReader(open("raw/regions.csv", newline=""))}
totals: dict[str, float] = {}
for row in csv.DictReader(open("build/clean.csv", newline="")):
    totals[row["region"]] = totals.get(row["region"], 0.0) + int(row["units"]) * float(row["unit_price"])
summary = [
    {"region": r, "manager": managers.get(r, "?"), "revenue": round(v, 2)}
    for r, v in sorted(totals.items())
]
with open("build/summary.json", "w") as fh:
    json.dump(summary, fh, indent=2)
    fh.write("\n")
