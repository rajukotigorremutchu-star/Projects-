"""JSON Lines reading with line-numbered rejects, and schema file I/O."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from schemaevo.infer import SCHEMA_VERSION, SchemaInferer


@dataclass(frozen=True)
class Reject:
    source: str
    line: int
    error: str


def read_jsonl(path: str | Path, rejects: list[Reject]) -> Iterator[dict]:
    """Yield one dict per valid line; append bad lines to ``rejects``.

    Blank lines are skipped. A line that is not valid JSON, or valid JSON that is
    not an object, becomes a reject instead of stopping the run.
    """
    path = Path(path)
    with path.open(encoding="utf-8") as handle:
        for number, raw in enumerate(handle, start=1):
            text = raw.strip()
            if not text:
                continue
            try:
                value = json.loads(text)
            except json.JSONDecodeError as exc:
                rejects.append(Reject(str(path), number, f"invalid JSON: {exc.msg}"))
                continue
            if not isinstance(value, dict):
                rejects.append(Reject(str(path), number, "line is not a JSON object"))
                continue
            yield value


def infer_files(paths: list[str | Path]) -> tuple[dict, list[Reject]]:
    """Infer one schema over all records of the given JSONL files."""
    rejects: list[Reject] = []
    inferer = SchemaInferer()
    for path in paths:
        inferer.add_all(read_jsonl(path, rejects))
    return inferer.schema(), rejects


def save_schema(schema: dict, path: str | Path) -> None:
    Path(path).write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def load_schema(path: str | Path) -> dict:
    schema = json.loads(Path(path).read_text(encoding="utf-8"))
    if schema.get("schema_version") != SCHEMA_VERSION or "fields" not in schema:
        raise ValueError(f"{path}: not a schemaevo schema (version {SCHEMA_VERSION})")
    return schema


def load_schema_or_infer(path: str | Path) -> tuple[dict, list[Reject]]:
    """Load a ``.json`` schema file, or infer one from a ``.jsonl`` data file."""
    if str(path).endswith(".jsonl"):
        return infer_files([path])
    return load_schema(path), []
