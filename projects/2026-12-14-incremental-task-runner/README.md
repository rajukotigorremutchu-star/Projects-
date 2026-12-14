# dagrun — incremental task-graph runner

## Problem

Small data and build pipelines often start as a shell script that reruns every
step every time. That is slow once a step takes minutes, and the usual fix, a
hand-written "skip if the output exists" check, is wrong as soon as an input or
the step itself changes. Make-style timestamps help but are fooled by
`git checkout`, copies and clock skew, and they rerun everything downstream even
when an upstream rerun produced the same bytes.

`dagrun` is a small, dependency-free runner for a JSON task file. It validates
the graph, orders it, shows what can run in parallel and the critical path, and
reruns only the tasks whose definition, inputs or outputs changed, by content
hash.

## Architecture

```
dagrun/
  graph.py        Task / TaskGraph: load + validate (unknown deps, duplicates,
                  two producers of one output, reading another task's output
                  without depending on it, cycles reported as a closed path),
                  deterministic topological order (Kahn + alphabetical ties),
                  target closure, parallel levels, critical path by duration
  incremental.py  SHA-256 of definitions and files, versioned JSON state saved
                  atomically after every task, plan() with per-task reasons,
                  run() with failure blocking and early cutoff
  cli.py          check, order, levels, critical-path, plan [--check], run [--force]
data/
  tasks.json      4-task sales pipeline: clean, validate_regions -> summarize -> report
  raw/, scripts/  its inputs and stdlib-only step scripts
  cyclic.json     a broken task file (a cycle plus an unknown dependency)
```

When is a task stale?

| Reason | Checked by |
|---|---|
| never run (no record in state) | plan and run |
| definition changed (command, deps, inputs or outputs list) | plan and run |
| input changed or missing (content hash) | plan and run |
| output missing or modified since the last run | plan and run |
| an upstream task is stale | plan only |

`plan` cannot know what an upstream rerun will write, so it marks everything
downstream as stale. `run` checks each task after its upstream tasks have
finished, against the real files: if the upstream rerun wrote identical bytes,
the downstream task is skipped (early cutoff). A failed task is removed from
state and blocks its dependents; unrelated tasks still run.

## Setup

```bash
cd projects/2026-12-14-incremental-task-runner
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 31 passed
```

## Usage

```bash
python -m dagrun check data/tasks.json            # ok: 4 tasks, no cycles
python -m dagrun levels data/tasks.json           # 1: clean validate_regions / 2: summarize / 3: report
python -m dagrun critical-path data/tasks.json    # clean -> summarize -> report  (6s)
python -m dagrun plan data/tasks.json             # RUN/skip per task with reasons
python -m dagrun run data/tasks.json              # builds data/build/report.md
python -m dagrun run data/tasks.json              # 0 ran, 4 skipped
python -m dagrun run data/tasks.json --target clean --force
python -m dagrun check data/cyclic.json           # exit 2, lists both problems
```

A task looks like this; `{python}` in a command becomes the running
interpreter, and paths are relative to the task file's folder:

```json
{"name": "summarize", "deps": ["clean", "validate_regions"],
 "command": ["{python}", "scripts/summarize.py"],
 "inputs": ["build/clean.csv", "raw/regions.csv", "scripts/summarize.py"],
 "outputs": ["build/summary.json"], "duration": 3}
```

Exit codes: 0 ok, 1 a task failed or was blocked (`run`) or something is stale
(`plan --check`), 2 invalid task file or unknown target.

## Design decisions

- **Content hashes, not timestamps.** Correct after checkouts and copies, at
  the cost of reading every input and output on each check.
- **Inputs are declared, not discovered.** Scripts are listed as inputs of
  their own task so editing a script reruns it. Nothing traces file access, so
  an undeclared input is invisible; the validator catches the common case of
  reading another task's declared output without a dependency.
- **Commands are argv lists, never a shell string**, so task files cannot
  smuggle in shell expansion and quoting is not an issue.
- **State is saved after every task** with write-then-rename, so an
  interrupted run keeps the work it finished.
- **Deterministic order** (alphabetical among ready tasks) keeps logs and tests
  stable.
- `duration` is a user estimate used only for `critical-path`; dagrun does not
  measure or learn it.

## Limitations

- Tasks run one at a time. `levels` shows what could run in parallel, but there
  is no worker pool.
- Inputs and outputs are single files; no globs or directories.
- No sandboxing: a task can read or write anything, and undeclared reads are
  not detected.
- Environment variables and tool versions are not part of the fingerprint.
- Large files are hashed in full on every `plan` and `run`; there is no
  mtime-based shortcut.
- Only tested on Linux with Python 3.13 and the small sample pipeline here; no
  performance measurements were made.
