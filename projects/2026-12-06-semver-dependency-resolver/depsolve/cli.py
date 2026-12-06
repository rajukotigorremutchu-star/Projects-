"""Command line interface.

    python -m depsolve resolve  REGISTRY MANIFEST [--lock LOCKFILE] [--out FILE]
    python -m depsolve versions REGISTRY PACKAGE RANGE
    python -m depsolve tree     REGISTRY MANIFEST
"""

from __future__ import annotations

import argparse
import json
import sys

from depsolve.constraint import Constraint, ConstraintError
from depsolve.registry import RegistryError, load_lockfile, load_manifest, load_registry
from depsolve.resolver import ResolutionError, resolve


def _resolve(args) -> int:
    registry = load_registry(args.registry)
    manifest = load_manifest(args.manifest)
    preferred = load_lockfile(args.lock) if args.lock else None
    result = resolve(registry, manifest, preferred)
    text = json.dumps(result.lockfile(), indent=2) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
    else:
        sys.stdout.write(text)
    if preferred:
        changed = sorted(n for n, v in result.selected.items() if preferred.get(n) != v)
        print(f"changed vs lockfile: {', '.join(changed) or 'none'}", file=sys.stderr)
    print(f"resolved {len(result.selected)} packages in {result.steps} steps "
          f"({result.backtracks} backtracks)", file=sys.stderr)
    return 0


def _versions(args) -> int:
    registry = load_registry(args.registry)
    if args.package not in registry:
        print(f"unknown package {args.package!r}", file=sys.stderr)
        return 1
    for v in Constraint.parse(args.range).filter(registry[args.package]):
        print(v)
    return 0


def _tree(args) -> int:
    registry = load_registry(args.registry)
    manifest = load_manifest(args.manifest)
    result = resolve(registry, manifest)

    def walk(name: str, prefix: str, seen: frozenset) -> None:
        children = sorted(result.edges[name])
        for i, child in enumerate(children):
            last = i == len(children) - 1
            mark = " (cycle)" if child in seen else ""
            print(f"{prefix}{'└── ' if last else '├── '}{child}@{result.selected[child]}{mark}")
            if not mark:
                walk(child, prefix + ("    " if last else "│   "), seen | {child})

    for name in sorted(manifest):
        print(f"{name}@{result.selected[name]}")
        walk(name, "", frozenset({name}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="depsolve", description="Resolve SemVer dependency graphs into a lockfile.")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("resolve", help="resolve a manifest and print a lockfile")
    r.add_argument("registry")
    r.add_argument("manifest")
    r.add_argument("--lock", help="existing lockfile whose versions are preferred")
    r.add_argument("--out", help="write the lockfile here instead of stdout")
    r.set_defaults(func=_resolve)
    v = sub.add_parser("versions", help="list versions of a package matching a range")
    v.add_argument("registry")
    v.add_argument("package")
    v.add_argument("range")
    v.set_defaults(func=_versions)
    t = sub.add_parser("tree", help="print the resolved dependency tree")
    t.add_argument("registry")
    t.add_argument("manifest")
    t.set_defaults(func=_tree)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ResolutionError as exc:
        print(f"resolution failed:\n{exc}", file=sys.stderr)
        return 2
    except (RegistryError, ConstraintError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
