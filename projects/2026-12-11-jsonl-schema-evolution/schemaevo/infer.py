"""Infer a field-level schema from JSON records.

Every field is addressed by a path: nested object keys are joined with ``.`` and
array elements get a ``[]`` suffix, so ``{"items": [{"sku": "A"}]}`` yields the
paths ``items``, ``items[]`` and ``items[].sku``.

For each path the inferer counts how often the field was present, how often it was
``null`` and which JSON types it held. "Required" is judged relative to the
enclosing object: ``shipping.city`` is required if it appears in every
``shipping`` object, even when ``shipping`` itself is optional.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable

SCHEMA_VERSION = 1
JSON_TYPES = ("boolean", "integer", "number", "string", "array", "object")


def json_type(value: Any) -> str:
    """Return the JSON type name of a decoded value."""
    if value is None:
        return "null"
    if isinstance(value, bool):  # bool is a subclass of int, check it first
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    raise TypeError(f"not a JSON value: {type(value).__name__}")


def parent_path(path: str) -> str:
    """Path of the object that contains ``path`` ("" for top-level fields)."""
    if path.endswith("[]"):
        return path[:-2]
    head, sep, _ = path.rpartition(".")
    return head if sep else ""


def normalize_types(types: Iterable[str]) -> list[str]:
    """Sort types and widen integer+number to number."""
    found = set(types)
    if "integer" in found and "number" in found:
        found.discard("integer")
    return [t for t in JSON_TYPES if t in found]


@dataclass
class FieldStats:
    present: int = 0
    nulls: int = 0
    types: Counter = field(default_factory=Counter)


class SchemaInferer:
    """Accumulates statistics over any number of records, then emits a schema."""

    def __init__(self) -> None:
        self.records = 0
        self.fields: dict[str, FieldStats] = {}
        self.object_counts: Counter = Counter()

    def add(self, record: dict) -> None:
        if not isinstance(record, dict):
            raise TypeError("records must be JSON objects")
        self.records += 1
        self._walk_object(record, "")

    def add_all(self, records: Iterable[dict]) -> "SchemaInferer":
        for record in records:
            self.add(record)
        return self

    def _walk_object(self, obj: dict, prefix: str) -> None:
        self.object_counts[prefix] += 1
        for key, value in obj.items():
            self._record(f"{prefix}.{key}" if prefix else key, value)

    def _record(self, path: str, value: Any) -> None:
        stats = self.fields.setdefault(path, FieldStats())
        stats.present += 1
        kind = json_type(value)
        if kind == "null":
            stats.nulls += 1
            return
        stats.types[kind] += 1
        if kind == "object":
            self._walk_object(value, path)
        elif kind == "array":
            for element in value:
                self._record(path + "[]", element)

    def schema(self) -> dict:
        """Return the inferred schema as a JSON-serialisable dict."""
        fields = {}
        for path in sorted(self.fields):
            stats = self.fields[path]
            if path.endswith("[]"):
                required = True  # element "presence" is not meaningful
            else:
                required = stats.present == self.object_counts[parent_path(path)]
            fields[path] = {
                "types": normalize_types(stats.types),
                "required": required,
                "nullable": stats.nulls > 0,
                "present": stats.present,
                "nulls": stats.nulls,
            }
        return {"schema_version": SCHEMA_VERSION, "records": self.records, "fields": fields}


def infer_schema(records: Iterable[dict]) -> dict:
    """Convenience wrapper: infer a schema from an iterable of records."""
    return SchemaInferer().add_all(records).schema()
