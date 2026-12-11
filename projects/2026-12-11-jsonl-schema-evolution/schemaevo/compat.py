"""Compare two schemas and classify each change for compatibility.

The terms follow schema-registry conventions:

* **backward** compatible: consumers using the *new* schema can still read data
  written with the *old* schema (upgrade readers first).
* **forward** compatible: consumers still on the *old* schema can read data
  written with the *new* schema (upgrade writers first).
* **full**: both at once.

A rule table, rather than heuristics, decides each case so the result for any
change can be read straight from :data:`RULES`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from schemaevo.infer import parent_path

MODES = ("backward", "forward", "full", "none")

# kind -> (backward_ok, forward_ok, explanation)
RULES: dict[str, tuple[bool, bool, str]] = {
    "added_optional": (True, True, "new optional field"),
    "added_required": (False, True, "old data lacks this field, new readers expect it"),
    "removed_optional": (True, True, "optional field dropped"),
    "removed_required": (True, False, "old readers expect this field, new data omits it"),
    "type_widened": (True, False, "new readers accept old types; old readers may get new types"),
    "type_narrowed": (False, True, "old data may hold types new readers reject"),
    "type_changed": (False, False, "type sets are incompatible in both directions"),
    "became_nullable": (True, False, "old readers may receive null"),
    "became_non_nullable": (False, True, "old data may contain null"),
    "became_optional": (True, False, "old readers expect the field on every record"),
    "became_required": (False, True, "old data may omit the field"),
}


@dataclass(frozen=True)
class Change:
    path: str
    kind: str
    detail: str
    backward_ok: bool
    forward_ok: bool

    def to_dict(self) -> dict:
        return asdict(self)


def _covers(accepting: list[str], produced: list[str]) -> bool:
    """True if every produced type is accepted (number accepts integer)."""
    accepted = set(accepting)
    return all(t in accepted or (t == "integer" and "number" in accepted) for t in produced)


def _has_ancestor(path: str, paths: set[str]) -> bool:
    parent = parent_path(path)
    while parent:
        if parent in paths:
            return True
        parent = parent_path(parent)
    return False


def _make(path: str, kind: str, detail: str = "") -> Change:
    backward_ok, forward_ok, why = RULES[kind]
    return Change(path, kind, detail or why, backward_ok, forward_ok)


def compare(old: dict, new: dict) -> list[Change]:
    """Return every change between two schemas, sorted by path.

    Fields nested under an added or removed field are not reported separately:
    the change to their ancestor already describes them.
    """
    old_fields, new_fields = old["fields"], new["fields"]
    added = set(new_fields) - set(old_fields)
    removed = set(old_fields) - set(new_fields)
    changes: list[Change] = []

    for path in sorted(added):
        if _has_ancestor(path, added):
            continue
        spec = new_fields[path]
        changes.append(_make(path, "added_required" if spec["required"] else "added_optional"))

    for path in sorted(removed):
        if _has_ancestor(path, removed):
            continue
        spec = old_fields[path]
        changes.append(_make(path, "removed_required" if spec["required"] else "removed_optional"))

    for path in sorted(set(old_fields) & set(new_fields)):
        before, after = old_fields[path], new_fields[path]
        changes.extend(_field_changes(path, before, after))

    changes.sort(key=lambda c: (c.path, c.kind))
    return changes


def _field_changes(path: str, before: dict, after: dict) -> list[Change]:
    out: list[Change] = []
    old_types, new_types = before["types"], after["types"]
    # A field seen only as null has no type evidence; don't call that a type change.
    if old_types and new_types and old_types != new_types:
        new_reads_old = _covers(new_types, old_types)
        old_reads_new = _covers(old_types, new_types)
        detail = f"{'|'.join(old_types)} -> {'|'.join(new_types)}"
        if new_reads_old and old_reads_new:
            pass  # e.g. same set in a different spelling; nothing to report
        elif new_reads_old:
            out.append(_make(path, "type_widened", detail))
        elif old_reads_new:
            out.append(_make(path, "type_narrowed", detail))
        else:
            out.append(_make(path, "type_changed", detail))
    if before["nullable"] != after["nullable"]:
        out.append(_make(path, "became_nullable" if after["nullable"] else "became_non_nullable"))
    if before["required"] != after["required"]:
        out.append(_make(path, "became_required" if after["required"] else "became_optional"))
    return out


def breaking(changes: list[Change], mode: str) -> list[Change]:
    """Changes that violate the given compatibility mode."""
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")
    if mode == "none":
        return []
    out = []
    for change in changes:
        if mode in ("backward", "full") and not change.backward_ok:
            out.append(change)
        elif mode in ("forward", "full") and not change.forward_ok:
            out.append(change)
    return out


def summarize(changes: list[Change]) -> dict:
    """Overall verdict per mode, for reports."""
    return {
        "changes": len(changes),
        "backward": all(c.backward_ok for c in changes),
        "forward": all(c.forward_ok for c in changes),
        "full": all(c.backward_ok and c.forward_ok for c in changes),
    }
