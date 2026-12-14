"""Fail if raw/regions.csv has a duplicate region or an empty manager."""
import csv
import sys

seen = set()
for row in csv.DictReader(open("raw/regions.csv", newline="")):
    if row["region"] in seen or not row["manager"].strip():
        sys.exit(f"bad regions row: {row}")
    seen.add(row["region"])
