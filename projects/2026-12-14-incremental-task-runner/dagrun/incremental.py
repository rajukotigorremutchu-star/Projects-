"""Fingerprints, saved state, stale-task planning and incremental execution.

A task's last successful run is recorded as hashes of its definition, its input
files and its output files. A task is stale when any of those differ now, when
it has never run, or (at plan time) when something upstream is stale. At run
time upstream tasks have already finished, so a downstream task is checked
against the real files: if an upstream rerun wrote byte-identical outputs, the
downstream task is skipped ("early cutoff").
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from dagrun.graph import Task, TaskGraph

MISSING = "missing"


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def hash_file(path: Path) -> str:
    if not path.is_file():
        return MISSING
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def definition_hash(task: Task) -> str:
    return hash_bytes(json.dumps(task.definition(), sort_keys=True).encode())


@dataclass
class State:
    """Per-task record of the last successful run, persisted as JSON."""

    records: dict[str, dict] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path) -> "State":
        if not path.is_file():
            return cls()
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != 1:
            return cls()  # unknown format: treat everything as never run
        return cls(data.get("tasks", {}))

    def save(self, path: Path) -> None:
        payload = {"version": 1, "tasks": dict(sorted(self.records.items()))}
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(path)  # atomic on POSIX, so a crash never leaves half a state file


def own_reasons(task: Task, root: Path, state: State) -> list[str]:
    """Why this task must run, looking only at its own definition and files."""
    record = state.records.get(task.name)
    if record is None:
        return ["never run"]
    reasons = []
    if record.get("definition") != definition_hash(task):
        reasons.append("definition changed")
    old_inputs = record.get("inputs", {})
    for inp in sorted(task.inputs):
        now = hash_file(root / inp)
        if now == MISSING:
            reasons.append(f"input missing: {inp}")
        elif old_inputs.get(inp) != now:
            reasons.append(f"input changed: {inp}")
    old_outputs = record.get("outputs", {})
    for out in sorted(task.outputs):
        now = hash_file(root / out)
        if now == MISSING:
            reasons.append(f"output missing: {out}")
        elif old_outputs.get(out) != now:
            reasons.append(f"output modified: {out}")
    return reasons


@dataclass
class PlanItem:
    name: str
    stale: bool
    reasons: list[str]


def plan(graph: TaskGraph, root: Path, state: State, targets: list[str] | None = None) -> list[PlanItem]:
    """Predict which tasks a run would execute, in run order, with reasons."""
    stale: set[str] = set()
    items = []
    for name in graph.topological_order(targets):
        task = graph.tasks[name]
        reasons = own_reasons(task, root, state)
        reasons += [f"upstream '{d}' is stale" for d in sorted(task.deps) if d in stale]
        if reasons:
            stale.add(name)
        items.append(PlanItem(name, bool(reasons), reasons))
    return items


@dataclass
class RunResult:
    name: str
    status: str  # "ran", "skipped", "failed", "blocked"
    reasons: list[str] = field(default_factory=list)
    detail: str = ""


Executor = Callable[[Task, Path], tuple[int, str]]


def subprocess_executor(task: Task, root: Path) -> tuple[int, str]:
    """Run the task's argv in `root`. `{python}` is replaced by the current interpreter."""
    if not task.command:
        return 0, ""
    argv = [sys.executable if part == "{python}" else part for part in task.command]
    proc = subprocess.run(argv, cwd=root, capture_output=True, text=True)
    return proc.returncode, (proc.stderr or proc.stdout).strip()


def run(
    graph: TaskGraph,
    root: Path,
    state_path: Path,
    targets: list[str] | None = None,
    executor: Executor = subprocess_executor,
    force: bool = False,
) -> list[RunResult]:
    """Run stale tasks in order. A failure blocks its dependents but not unrelated tasks."""
    state = State.load(state_path)
    results: list[RunResult] = []
    bad: set[str] = set()
    for name in graph.topological_order(targets):
        task = graph.tasks[name]
        failed_deps = sorted(d for d in task.deps if d in bad)
        if failed_deps:
            bad.add(name)
            results.append(RunResult(name, "blocked", detail="upstream failed: " + ", ".join(failed_deps)))
            continue
        reasons = ["forced"] if force else own_reasons(task, root, state)
        if not reasons:
            results.append(RunResult(name, "skipped"))
            continue
        code, output = executor(task, root)
        missing = [o for o in task.outputs if hash_file(root / o) == MISSING]
        if code != 0 or missing:
            bad.add(name)
            detail = f"exit code {code}" if code != 0 else "declared output not written: " + ", ".join(missing)
            if output:
                detail += f" ({output.splitlines()[-1]})"
            state.records.pop(name, None)  # never trust a half-finished run
            state.save(state_path)
            results.append(RunResult(name, "failed", reasons, detail))
            continue
        state.records[name] = {
            "definition": definition_hash(task),
            "inputs": {i: hash_file(root / i) for i in sorted(task.inputs)},
            "outputs": {o: hash_file(root / o) for o in sorted(task.outputs)},
        }
        state.save(state_path)  # after each task, so an interrupted run keeps its progress
        results.append(RunResult(name, "ran", reasons))
    return results
