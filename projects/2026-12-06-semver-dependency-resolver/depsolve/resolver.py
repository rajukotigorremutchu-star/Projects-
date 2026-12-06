"""Backtracking dependency resolver.

The resolver picks one version per package so that every dependency
constraint in the selected graph holds. It searches depth first:

1. Choose the undecided package with the fewest remaining candidates
   (most-constrained-first keeps the search tree narrow).
2. Try its candidates newest first, except that a version pinned in an
   existing lockfile is tried before the others ("minimal upgrade").
3. Reject a candidate early if any of its own dependencies contradict a
   version already selected.
4. If no candidate works, backtrack. The conflict seen at the deepest
   point of the search is kept to explain an unsatisfiable request.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from depsolve.constraint import Constraint
from depsolve.version import Version

# name -> version -> {dependency name: constraint}
Registry = dict[str, dict[Version, dict[str, Constraint]]]

ROOT = "<root>"


@dataclass(frozen=True)
class Requirement:
    constraint: Constraint
    required_by: str  # "<root>" or "name@version"

    def __str__(self) -> str:
        return f"{self.constraint} (from {self.required_by})"


@dataclass
class Conflict:
    package: str
    requirements: list[Requirement]
    reason: str
    depth: int

    def explain(self) -> str:
        lines = [f"cannot select a version of {self.package!r}: {self.reason}"]
        lines += [f"  - requires {r}" for r in self.requirements]
        return "\n".join(lines)


class ResolutionError(Exception):
    def __init__(self, conflict: Conflict | None, message: str | None = None):
        self.conflict = conflict
        super().__init__(message or (conflict.explain() if conflict else "resolution failed"))


@dataclass
class Resolution:
    selected: dict[str, Version]
    edges: dict[str, dict[str, Version]]
    steps: int
    backtracks: int

    def lockfile(self) -> dict:
        return {
            "packages": {
                name: {
                    "version": str(self.selected[name]),
                    "dependencies": {d: str(v) for d, v in sorted(self.edges[name].items())},
                }
                for name in sorted(self.selected)
            }
        }


@dataclass
class _State:
    selected: dict[str, Version] = field(default_factory=dict)
    requirements: dict[str, list[Requirement]] = field(default_factory=dict)

    def copy(self) -> "_State":
        return _State(dict(self.selected), {k: list(v) for k, v in self.requirements.items()})


class Resolver:
    def __init__(self, registry: Registry, max_steps: int = 100_000):
        self.registry = registry
        self.max_steps = max_steps
        self.steps = 0
        self.backtracks = 0
        self._deepest: Conflict | None = None

    def resolve(self, root_deps: dict[str, Constraint],
                preferred: dict[str, Version] | None = None) -> Resolution:
        self.steps = self.backtracks = 0
        self._deepest = None
        self._preferred = preferred or {}
        state = _State()
        for name, c in root_deps.items():
            state.requirements.setdefault(name, []).append(Requirement(c, ROOT))
        result = self._search(state)
        if result is None:
            raise ResolutionError(self._deepest)
        edges = {
            name: {d: result.selected[d] for d in self.registry[name][v]}
            for name, v in result.selected.items()
        }
        return Resolution(result.selected, edges, self.steps, self.backtracks)

    # -- search -----------------------------------------------------------

    def candidates(self, name: str, reqs: list[Requirement]) -> list[Version]:
        available = self.registry.get(name, {})
        ok = [v for v in available if all(r.constraint.allows(v) for r in reqs)]
        ok.sort(reverse=True)
        pref = self._preferred.get(name)
        if pref in ok:
            ok.remove(pref)
            ok.insert(0, pref)
        return ok

    def _record(self, conflict: Conflict) -> None:
        if self._deepest is None or conflict.depth > self._deepest.depth:
            self._deepest = conflict

    def _search(self, state: _State) -> _State | None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise ResolutionError(None, f"gave up after {self.max_steps} steps")

        pending = [n for n in state.requirements if n not in state.selected]
        if not pending:
            return state
        depth = len(state.selected)

        options = {n: self.candidates(n, state.requirements[n]) for n in pending}
        name = min(pending, key=lambda n: (len(options[n]), n))
        reqs = state.requirements[name]
        if not options[name]:
            reason = ("package not found in registry" if name not in self.registry
                      else "no version satisfies all requirements")
            self._record(Conflict(name, list(reqs), reason, depth))
            return None

        for version in options[name]:
            deps = self.registry[name][version]
            clash = self._clash(state, deps)
            if clash is not None:
                dep, constraint = clash
                self._record(Conflict(
                    dep,
                    state.requirements.get(dep, []) + [Requirement(constraint, f"{name}@{version}")],
                    f"already selected {dep}@{state.selected[dep]}",
                    depth,
                ))
                continue
            nxt = state.copy()
            nxt.selected[name] = version
            for dep, constraint in deps.items():
                nxt.requirements.setdefault(dep, []).append(
                    Requirement(constraint, f"{name}@{version}"))
            found = self._search(nxt)
            if found is not None:
                return found
            self.backtracks += 1
        return None

    @staticmethod
    def _clash(state: _State, deps: dict[str, Constraint]):
        for dep, constraint in deps.items():
            chosen = state.selected.get(dep)
            if chosen is not None and not constraint.allows(chosen):
                return dep, constraint
        return None


def resolve(registry: Registry, root_deps: dict[str, Constraint],
            preferred: dict[str, Version] | None = None, max_steps: int = 100_000) -> Resolution:
    return Resolver(registry, max_steps).resolve(root_deps, preferred)
