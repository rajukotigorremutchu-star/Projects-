"""Task definitions, graph validation and ordering."""

from __future__ import annotations

import heapq
import json
from dataclasses import dataclass, field
from pathlib import Path


class GraphError(ValueError):
    """Raised when a task file or graph is invalid. `problems` lists every issue."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass(frozen=True)
class Task:
    name: str
    command: tuple[str, ...] = ()
    deps: tuple[str, ...] = ()
    inputs: tuple[str, ...] = ()
    outputs: tuple[str, ...] = ()
    duration: float = 1.0  # estimated seconds, used only for the critical path

    def definition(self) -> dict:
        """The parts of a task that, if edited, make its previous result stale."""
        return {
            "command": list(self.command),
            "deps": sorted(self.deps),
            "inputs": sorted(self.inputs),
            "outputs": sorted(self.outputs),
        }


@dataclass
class TaskGraph:
    tasks: dict[str, Task] = field(default_factory=dict)

    # ---------- construction ----------

    @classmethod
    def from_dicts(cls, items: list[dict]) -> "TaskGraph":
        problems: list[str] = []
        tasks: dict[str, Task] = {}
        for i, item in enumerate(items):
            name = item.get("name")
            if not isinstance(name, str) or not name:
                problems.append(f"task #{i}: missing or empty 'name'")
                continue
            if name in tasks:
                problems.append(f"task '{name}': defined more than once")
                continue
            unknown = set(item) - {"name", "command", "deps", "inputs", "outputs", "duration"}
            if unknown:
                problems.append(f"task '{name}': unknown field(s) {sorted(unknown)}")
            duration = item.get("duration", 1.0)
            if not isinstance(duration, (int, float)) or duration < 0:
                problems.append(f"task '{name}': duration must be a non-negative number")
                duration = 1.0
            tasks[name] = Task(
                name=name,
                command=tuple(item.get("command", ())),
                deps=tuple(item.get("deps", ())),
                inputs=tuple(item.get("inputs", ())),
                outputs=tuple(item.get("outputs", ())),
                duration=float(duration),
            )
        graph = cls(tasks)
        # Cycle search ignores unknown deps, so it is safe to run on a graph with
        # bad references; reporting both at once saves a fix-and-retry round.
        problems.extend(graph._check_references())
        cycle = graph.find_cycle()
        if cycle:
            problems.append("dependency cycle: " + " -> ".join(cycle))
        if problems:
            raise GraphError(problems)
        return graph

    @classmethod
    def load(cls, path: str | Path) -> "TaskGraph":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        items = data["tasks"] if isinstance(data, dict) else data
        return cls.from_dicts(items)

    def _check_references(self) -> list[str]:
        problems = []
        producers: dict[str, str] = {}
        for task in self.tasks.values():
            for dep in task.deps:
                if dep not in self.tasks:
                    problems.append(f"task '{task.name}': unknown dependency '{dep}'")
                elif dep == task.name:
                    problems.append(f"task '{task.name}': depends on itself")
            for out in task.outputs:
                if out in producers:
                    problems.append(
                        f"output '{out}' is produced by both '{producers[out]}' and '{task.name}'"
                    )
                producers[out] = task.name
        # A task that reads another task's output must depend on it (directly or not),
        # otherwise ordering is luck.
        for task in self.tasks.values():
            for inp in task.inputs:
                owner = producers.get(inp)
                if owner and owner != task.name and owner not in self.ancestors(task.name):
                    problems.append(
                        f"task '{task.name}' reads '{inp}' produced by '{owner}' "
                        f"but does not depend on it"
                    )
        return problems

    # ---------- structure ----------

    def dependents(self) -> dict[str, list[str]]:
        result: dict[str, list[str]] = {name: [] for name in self.tasks}
        for task in self.tasks.values():
            for dep in task.deps:
                if dep in result:
                    result[dep].append(task.name)
        return {k: sorted(v) for k, v in result.items()}

    def ancestors(self, name: str) -> set[str]:
        seen: set[str] = set()
        stack = [d for d in self.tasks[name].deps if d in self.tasks]
        while stack:
            cur = stack.pop()
            if cur in seen:
                continue
            seen.add(cur)
            stack.extend(d for d in self.tasks[cur].deps if d in self.tasks)
        return seen

    def find_cycle(self) -> list[str] | None:
        """Return one cycle as a closed path (first == last), or None."""
        WHITE, GREY, BLACK = 0, 1, 2
        color = {n: WHITE for n in self.tasks}
        stack_path: list[str] = []

        def visit(node: str) -> list[str] | None:
            color[node] = GREY
            stack_path.append(node)
            for dep in sorted(self.tasks[node].deps):
                if dep not in self.tasks:
                    continue
                if color[dep] == GREY:
                    start = stack_path.index(dep)
                    return stack_path[start:] + [dep]
                if color[dep] == WHITE:
                    found = visit(dep)
                    if found:
                        return found
            stack_path.pop()
            color[node] = BLACK
            return None

        for name in sorted(self.tasks):
            if color[name] == WHITE:
                found = visit(name)
                if found:
                    return list(reversed(found))  # read as "a -> b" meaning a runs before b
        return None

    # ---------- ordering ----------

    def topological_order(self, targets: list[str] | None = None) -> list[str]:
        """Kahn's algorithm with alphabetical tie-breaking, so output is deterministic."""
        names = self.closure(targets) if targets else set(self.tasks)
        indegree = {n: sum(1 for d in self.tasks[n].deps if d in names) for n in names}
        dependents = self.dependents()
        heap = [n for n, deg in indegree.items() if deg == 0]
        heapq.heapify(heap)
        order = []
        while heap:
            cur = heapq.heappop(heap)
            order.append(cur)
            for nxt in dependents[cur]:
                if nxt in names:
                    indegree[nxt] -= 1
                    if indegree[nxt] == 0:
                        heapq.heappush(heap, nxt)
        return order

    def closure(self, targets: list[str]) -> set[str]:
        """The targets plus everything they transitively depend on."""
        missing = [t for t in targets if t not in self.tasks]
        if missing:
            raise GraphError([f"unknown target '{t}'" for t in missing])
        names = set(targets)
        for t in targets:
            names |= self.ancestors(t)
        return names

    def levels(self, targets: list[str] | None = None) -> list[list[str]]:
        """Group tasks into waves; every task in a wave can run in parallel."""
        depth: dict[str, int] = {}
        for name in self.topological_order(targets):
            deps = [depth[d] for d in self.tasks[name].deps if d in depth]
            depth[name] = 1 + max(deps) if deps else 0
        waves: list[list[str]] = [[] for _ in range(max(depth.values(), default=-1) + 1)]
        for name, d in depth.items():
            waves[d].append(name)
        return [sorted(w) for w in waves]

    def critical_path(self, targets: list[str] | None = None) -> tuple[list[str], float]:
        """Longest chain by summed `duration`: a lower bound on wall time with unlimited workers."""
        finish: dict[str, float] = {}
        prev: dict[str, str | None] = {}
        for name in self.topological_order(targets):
            best, best_dep = 0.0, None
            for dep in sorted(self.tasks[name].deps):
                if dep in finish and finish[dep] > best:
                    best, best_dep = finish[dep], dep
            finish[name] = best + self.tasks[name].duration
            prev[name] = best_dep
        if not finish:
            return [], 0.0
        end = max(sorted(finish), key=lambda n: finish[n])
        path = []
        cur: str | None = end
        while cur is not None:
            path.append(cur)
            cur = prev[cur]
        return list(reversed(path)), finish[end]
