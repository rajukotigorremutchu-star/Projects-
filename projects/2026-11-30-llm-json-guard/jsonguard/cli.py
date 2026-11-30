"""CLI for jsonguard.

  python -m jsonguard check SCHEMA.json REPLY.txt     parse + validate one reply
  python -m jsonguard eval  SCHEMA.json CASES.jsonl   score a batch of replies
  python -m jsonguard retry SCHEMA.json SCRIPT.json   run the re-ask loop on a scripted model

Exit codes: 0 = valid / done, 1 = reply invalid or retry gave up, 2 = bad input.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

from .guard import ScriptedModel, check_reply, generate
from .schema import SchemaError, check_schema


def load_schema(path: str | Path) -> dict:
    schema = json.loads(Path(path).read_text(encoding="utf-8"))
    check_schema(schema)
    return schema


def evaluate(schema: dict, cases: list[dict]) -> dict:
    """Score replies: strict JSON, parseable after repair, schema-valid."""
    rows, repair_counts = [], Counter()
    for case in cases:
        parsed, errors = check_reply(case["output"], schema)
        repair_counts.update(parsed.repairs)
        rows.append({"id": case["id"], "strict_json": parsed.strict,
                     "parsed": parsed.ok, "valid": not errors,
                     "repairs": parsed.repairs, "errors": errors})
    return {
        "total": len(rows),
        "strict_json": sum(r["strict_json"] for r in rows),
        "parsed_after_repair": sum(r["parsed"] for r in rows),
        "schema_valid": sum(r["valid"] for r in rows),
        "repairs": dict(sorted(repair_counts.items())),
        "cases": rows,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="jsonguard", description="Parse, repair and validate LLM JSON.")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("check", "eval", "retry"):
        s = sub.add_parser(name)
        s.add_argument("schema")
        s.add_argument("input")
    s.add_argument("--max-attempts", type=int, default=3)
    a = p.parse_args(argv)
    try:
        schema = load_schema(a.schema)
        text = Path(a.input).read_text(encoding="utf-8")
        if a.cmd == "eval":
            cases = [json.loads(line) for line in text.splitlines() if line.strip()]
        elif a.cmd == "retry":
            script = json.loads(text)
    except (OSError, ValueError, SchemaError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if a.cmd == "check":
        parsed, errors = check_reply(text, schema)
        print(json.dumps({**parsed.to_dict(), "errors": errors}, indent=2))
        return 0 if not errors else 1
    if a.cmd == "eval":
        report = evaluate(schema, cases)
        print(json.dumps(report, indent=2))
        print(f"{report['total']} replies: {report['strict_json']} strict JSON, "
              f"{report['parsed_after_repair']} parsed after repair, "
              f"{report['schema_valid']} schema-valid", file=sys.stderr)
        return 0
    model = ScriptedModel(script["replies"])
    try:
        result = generate(model, script["prompt"], schema, a.max_attempts)
    except RuntimeError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(result.to_dict(), indent=2))
    return 0 if result.ok else 1
