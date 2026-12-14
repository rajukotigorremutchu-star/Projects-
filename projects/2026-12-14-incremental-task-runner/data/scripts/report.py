"""Render build/summary.json as a Markdown table in build/report.md."""
import json

rows = json.load(open("build/summary.json"))
lines = ["| Region | Manager | Revenue |", "|---|---|---:|"]
lines += [f"| {r['region']} | {r['manager']} | {r['revenue']:.2f} |" for r in rows]
lines.append(f"| **total** | | {sum(r['revenue'] for r in rows):.2f} |")
open("build/report.md", "w").write("\n".join(lines) + "\n")
