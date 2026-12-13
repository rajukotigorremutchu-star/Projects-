"""Command line interface.

Input is one JSON file::

    {"sources": [{"id": "S1", "text": "..."}, ...],
     "answers": [{"name": "draft-a", "text": "... [S1] ..."}, ...]}

Exit codes: 0 every checked answer passed, 1 at least one failed, 2 bad input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from citecheck.checker import Policy, Report, check_answer

MARKS = {
    "supported": "ok  ",
    "weak": "weak",
    "unsupported": "FAIL",
    "number_mismatch": "FAIL",
    "negation_mismatch": "FAIL",
    "invalid_citation": "FAIL",
    "uncited": "cite",
    "skipped": "skip",
}


class InputError(ValueError):
    pass


def load_case(path: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Read sources and answers from the JSON file, validating the shape."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise InputError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InputError("top level must be an object with 'sources' and 'answers'")
    sources: dict[str, str] = {}
    for i, src in enumerate(data.get("sources") or []):
        if not isinstance(src, dict) or not isinstance(src.get("id"), str) or not isinstance(src.get("text"), str):
            raise InputError(f"sources[{i}] needs string 'id' and 'text'")
        if src["id"] in sources:
            raise InputError(f"duplicate source id {src['id']!r}")
        sources[src["id"]] = src["text"]
    answers = []
    for i, ans in enumerate(data.get("answers") or []):
        if not isinstance(ans, dict) or not isinstance(ans.get("text"), str):
            raise InputError(f"answers[{i}] needs a string 'text'")
        answers.append((str(ans.get("name") or f"answer-{i + 1}"), ans["text"]))
    if not sources:
        raise InputError("no sources given")
    if not answers:
        raise InputError("no answers given")
    return sources, answers


def _shorten(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 3] + "..."


def render_text(report: Report) -> str:
    c = report.counts
    status = "PASS" if report.passed else "FAIL"
    lines = [
        f"{report.name}: {status}  groundedness {report.groundedness:.2f} "
        f"({c['supported']} supported, {c['weak']} weak, {report.checked} checked)",
    ]
    for r in report.results:
        cites = ",".join(r.sentence.citations) or "-"
        lines.append(f"  [{MARKS[r.verdict]}] #{r.sentence.index} {_shorten(r.sentence.text, 70)}")
        lines.append(f"         {r.verdict}: {r.reason}; cited {cites}")
        if r.suggestion:
            lines.append(f"         hint: {r.suggestion}")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="citecheck", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    chk = sub.add_parser("check", help="check answers in a JSON case file")
    chk.add_argument("case", type=Path)
    chk.add_argument("--answer", action="append", help="only check answers with this name (repeatable)")
    chk.add_argument("--supported", type=float, default=Policy.supported_threshold, help="score for 'supported'")
    chk.add_argument("--weak", type=float, default=Policy.weak_threshold, help="score below which a claim fails")
    chk.add_argument("--min-tokens", type=int, default=Policy.min_content_tokens, help="skip shorter sentences")
    chk.add_argument("--window", type=int, default=Policy.window_size, help="max source sentences per window")
    chk.add_argument("--allow-uncited", action="store_true", help="uncited sentences do not fail the answer")
    chk.add_argument("--format", choices=("text", "json"), default="text")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        policy = Policy(
            supported_threshold=args.supported,
            weak_threshold=args.weak,
            min_content_tokens=args.min_tokens,
            require_citations=not args.allow_uncited,
            window_size=args.window,
        )
        sources, answers = load_case(args.case)
    except (InputError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.answer:
        wanted = set(args.answer)
        answers = [(n, t) for n, t in answers if n in wanted]
        missing = wanted - {n for n, _ in answers}
        if missing:
            print(f"error: no answer named {', '.join(sorted(missing))}", file=sys.stderr)
            return 2

    reports = [check_answer(text, sources, policy, name) for name, text in answers]
    if args.format == "json":
        print(json.dumps({"passed": all(r.passed for r in reports), "answers": [r.to_dict() for r in reports]}, indent=2))
    else:
        print("\n\n".join(render_text(r) for r in reports))
    return 0 if all(r.passed for r in reports) else 1
