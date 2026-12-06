"""JSON loaders for the package registry, the project manifest and lockfiles.

registry.json:  {"name": {"1.2.0": {"dep": "^2.0"}, ...}, ...}
manifest.json:  {"name": "app", "dependencies": {"dep": "^1.0"}}
lockfile:       the output of Resolution.lockfile()
"""

from __future__ import annotations

import json
from pathlib import Path

from depsolve.constraint import Constraint, ConstraintError
from depsolve.resolver import Registry
from depsolve.version import Version, VersionError


class RegistryError(ValueError):
    """Raised for malformed registry, manifest or lockfile content."""


def parse_registry(raw: dict) -> Registry:
    if not isinstance(raw, dict):
        raise RegistryError("registry must be a JSON object of packages")
    registry: Registry = {}
    for name, versions in raw.items():
        if not isinstance(versions, dict):
            raise RegistryError(f"{name}: versions must be an object")
        registry[name] = {}
        for vtext, deps in versions.items():
            try:
                version = Version.parse(vtext)
            except VersionError as exc:
                raise RegistryError(f"{name}: {exc}") from exc
            if version in registry[name]:
                raise RegistryError(f"{name}: duplicate version {vtext} (build metadata is ignored)")
            registry[name][version] = parse_dependencies(deps or {}, f"{name}@{vtext}")
    return registry


def parse_dependencies(raw: dict, where: str) -> dict[str, Constraint]:
    if not isinstance(raw, dict):
        raise RegistryError(f"{where}: dependencies must be an object")
    out = {}
    for dep, text in raw.items():
        try:
            out[dep] = Constraint.parse(str(text))
        except ConstraintError as exc:
            raise RegistryError(f"{where} -> {dep}: {exc}") from exc
    return out


def parse_lockfile(raw: dict) -> dict[str, Version]:
    try:
        return {name: Version.parse(entry["version"]) for name, entry in raw["packages"].items()}
    except (KeyError, TypeError, VersionError) as exc:
        raise RegistryError(f"malformed lockfile: {exc}") from exc


def _read_json(path: str | Path) -> dict:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RegistryError(f"{path}: invalid JSON ({exc})") from exc


def load_registry(path: str | Path) -> Registry:
    return parse_registry(_read_json(path))


def load_manifest(path: str | Path) -> dict[str, Constraint]:
    raw = _read_json(path)
    return parse_dependencies(raw.get("dependencies", {}), raw.get("name", "manifest"))


def load_lockfile(path: str | Path) -> dict[str, Version]:
    return parse_lockfile(_read_json(path))
