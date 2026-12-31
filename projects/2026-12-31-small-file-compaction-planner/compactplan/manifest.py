"""Manifest loading: one row per data file (path, partition, size, modified time).

The manifest is a CSV with the header ``path,partition,size_bytes,modified_at``.
``modified_at`` is an ISO-8601 timestamp; a value without a UTC offset is read
as UTC. Every problem is reported with its line number and loading stops at
the first one, so a bad manifest never produces a partial plan.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone

REQUIRED_COLUMNS = ("path", "partition", "size_bytes", "modified_at")


class ManifestError(ValueError):
    """The manifest cannot be used; the message names the line."""


@dataclass(frozen=True)
class FileEntry:
    path: str
    partition: str
    size_bytes: int
    modified_at: datetime


def parse_time(value: str) -> datetime:
    """Parse an ISO-8601 timestamp; naive values are taken as UTC."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_rows(rows, source: str = "<manifest>") -> list[FileEntry]:
    """Turn CSV dict rows (header already consumed, data starts on line 2)."""
    entries: list[FileEntry] = []
    seen: dict[str, int] = {}
    for line, row in enumerate(rows, start=2):
        where = f"{source}:{line}"
        path = (row.get("path") or "").strip()
        partition = (row.get("partition") or "").strip()
        if not path:
            raise ManifestError(f"{where}: empty path")
        if path in seen:
            raise ManifestError(f"{where}: duplicate path {path!r} (first on line {seen[path]})")
        seen[path] = line
        raw_size = (row.get("size_bytes") or "").strip()
        try:
            size = int(raw_size)
        except ValueError:
            raise ManifestError(f"{where}: size_bytes {raw_size!r} is not an integer") from None
        if size < 0:
            raise ManifestError(f"{where}: negative size_bytes {size}")
        raw_time = (row.get("modified_at") or "").strip()
        try:
            modified = parse_time(raw_time)
        except ValueError:
            raise ManifestError(f"{where}: modified_at {raw_time!r} is not ISO-8601") from None
        entries.append(FileEntry(path, partition, size, modified))
    return entries


def load_manifest(path: str) -> list[FileEntry]:
    try:
        handle = open(path, newline="", encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"{path}: cannot open ({exc.strerror})") from None
    with handle:
        reader = csv.DictReader(handle)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ManifestError(f"{path}:1: missing column(s) {', '.join(missing)}")
        return parse_rows(reader, source=path)


def by_partition(entries: list[FileEntry]) -> dict[str, list[FileEntry]]:
    groups: dict[str, list[FileEntry]] = {}
    for entry in entries:
        groups.setdefault(entry.partition, []).append(entry)
    return dict(sorted(groups.items()))
