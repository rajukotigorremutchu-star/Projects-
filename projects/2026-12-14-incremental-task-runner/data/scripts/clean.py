"""Drop rows with missing or non-positive units; write build/clean.csv."""
import csv
from pathlib import Path

Path("build").mkdir(exist_ok=True)
with open("raw/sales.csv", newline="") as src, open("build/clean.csv", "w", newline="") as dst:
    reader = csv.DictReader(src)
    writer = csv.DictWriter(dst, fieldnames=reader.fieldnames)
    writer.writeheader()
    for row in reader:
        if row["units"] and int(row["units"]) > 0:
            writer.writerow(row)
