"""Text and JSON reports."""

from __future__ import annotations

from datetime import datetime

from freshwatch.checks import ERROR, TableResult
from freshwatch.rootcause import Attribution, impact, root_problems

_ORDER = {"failing": 0, "blocked": 1, "warn": 2, "ok": 3}



def build_report(
    as_of: datetime,
    results: dict[str, TableResult],
    attributions: dict[str, Attribution],
    problems: list[str],
) -> dict:
    roots = root_problems(attributions)
    blast = impact(attributions)
    tables = []
    for name, res in results.items():
        att = attributions[name]
        tables.append({
            "table": name,
            "status": att.status,
            "due": res.due,
            "loaded": res.loaded,
            "reloads": res.reloads,
            "latest_partition": res.latest_partition,
            "data_age_hours": None if res.data_age is None
            else round(res.data_age.total_seconds() / 3600, 2),
            "root_tables": att.root_tables,
            "findings": [
                dict(f.to_dict(), caused_by=[list(c) for c in att.causes.get(f.partition, [])])
                if f.severity == ERROR else f.to_dict()
                for f in res.findings
            ],
        })
    tables.sort(key=lambda t: (_ORDER[t["status"]], t["table"]))
    counts = {s: sum(t["status"] == s for t in tables) for s in _ORDER}
    return {
        "as_of": as_of.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "summary": counts,
        "root_problems": [
            {"table": t, "partition": p, "impacts": [list(r) for r in blast[(t, p)]]}
            for t, p in roots
        ],
        "tables": tables,
        "input_problems": problems,
    }


def render_text(report: dict) -> str:
    s = report["summary"]
    lines = [
        f"freshwatch as of {report['as_of']}: {s['failing']} failing, "
        f"{s['blocked']} blocked, {s['warn']} warn, {s['ok']} ok",
        "",
    ]
    if report["root_problems"]:
        lines.append("Root problems (fix these first):")
        for rp in report["root_problems"]:
            hit = ", ".join(f"{t} {p}" for t, p in rp["impacts"]) or "nothing downstream"
            lines.append(f"  {rp['table']} {rp['partition']}  -> blocks {hit}")
        lines.append("")
    lines.append(f"{'table':<16} {'status':<8} {'loaded/due':>10} {'age':>8}  latest")
    for t in report["tables"]:
        age = "no data" if t["data_age_hours"] is None else f"{t['data_age_hours']:.1f}h"
        lines.append(
            f"{t['table']:<16} {t['status']:<8} {t['loaded']:>4}/{t['due']:<5} "
            f"{age:>8}  {t['latest_partition'] or '-'}"
        )
        for f in t["findings"]:
            via = ""
            if f.get("caused_by"):
                via = "  [upstream: " + ", ".join(f"{a} {b}" for a, b in f["caused_by"]) + "]"
            lines.append(f"    {f['severity']:<5} {f['kind']:<7} {f['partition']}: {f['detail']}{via}")
    if report["input_problems"]:
        lines += ["", f"Skipped {len(report['input_problems'])} load-log row(s):"]
        lines += [f"  {p}" for p in report["input_problems"]]
    return "\n".join(lines)
