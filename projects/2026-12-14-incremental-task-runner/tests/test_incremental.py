import json

from dagrun.graph import TaskGraph
from dagrun.incremental import State, plan, run


def statuses(results):
    return {r.name: r.status for r in results}


def load(workspace):
    return TaskGraph.load(workspace / "tasks.json")


def test_first_run_builds_everything_and_second_run_skips(workspace):
    g, state = load(workspace), workspace / "state.json"
    first = run(g, workspace, state)
    assert set(statuses(first).values()) == {"ran"}
    report = (workspace / "build/report.md").read_text()
    assert "| **total** | | 88.00 |" in report
    second = run(g, workspace, state)
    assert set(statuses(second).values()) == {"skipped"}
    assert all(not item.stale for item in plan(g, workspace, State.load(state)))


def test_input_change_reruns_only_affected_tasks(workspace):
    g, state = load(workspace), workspace / "state.json"
    run(g, workspace, state)
    regions = workspace / "raw/regions.csv"
    regions.write_text(regions.read_text().replace("Ramos", "Ito"))
    items = {i.name: i for i in plan(g, workspace, State.load(state))}
    assert items["validate_regions"].reasons == ["input changed: raw/regions.csv"]
    assert not items["clean"].stale
    assert statuses(run(g, workspace, state)) == {
        "clean": "skipped", "validate_regions": "ran", "summarize": "ran", "report": "ran",
    }
    assert "Ito" in (workspace / "build/report.md").read_text()


def test_early_cutoff_when_upstream_output_is_unchanged(workspace):
    g, state = load(workspace), workspace / "state.json"
    run(g, workspace, state)
    # Change a row that clean.py drops anyway: clean reruns, writes identical output.
    sales = workspace / "raw/sales.csv"
    sales.write_text(sales.read_text().replace("north,gizmo,-2", "north,gizmo,-9"))
    predicted = {i.name: i.stale for i in plan(g, workspace, State.load(state))}
    assert predicted["summarize"] and predicted["report"]  # plan is pessimistic
    assert statuses(run(g, workspace, state)) == {
        "clean": "ran", "validate_regions": "skipped", "summarize": "skipped", "report": "skipped",
    }


def test_deleted_or_edited_output_is_rebuilt(workspace):
    g, state = load(workspace), workspace / "state.json"
    run(g, workspace, state)
    (workspace / "build/report.md").write_text("hand edit\n")
    (workspace / "build/summary.json").unlink()
    reasons = {i.name: i.reasons for i in plan(g, workspace, State.load(state))}
    assert reasons["summarize"] == ["output missing: build/summary.json"]
    assert "output modified: build/report.md" in reasons["report"]
    run(g, workspace, state)
    assert "88.00" in (workspace / "build/report.md").read_text()


def test_definition_change_marks_task_stale(workspace):
    g, state = load(workspace), workspace / "state.json"
    run(g, workspace, state)
    data = json.loads((workspace / "tasks.json").read_text())
    data["tasks"][3]["command"].append("--unused-flag")
    g2 = TaskGraph.from_dicts(data["tasks"])
    items = {i.name: i.reasons for i in plan(g2, workspace, State.load(state))}
    assert items["report"] == ["definition changed"]
    assert items["summarize"] == []


def test_failure_blocks_dependents_but_not_siblings(workspace):
    g, state = load(workspace), workspace / "state.json"
    (workspace / "raw/regions.csv").write_text("region,manager\neast,\n")
    results = {r.name: r for r in run(g, workspace, state)}
    assert results["validate_regions"].status == "failed"
    assert "exit code 1" in results["validate_regions"].detail
    assert results["clean"].status == "ran"
    assert results["summarize"].status == "blocked"
    assert results["report"].status == "blocked"
    assert "validate_regions" not in State.load(state).records


def test_missing_declared_output_is_a_failure(tmp_path):
    g = TaskGraph.from_dicts([{"name": "t", "outputs": ["never.txt"]}])
    (r,) = run(g, tmp_path, tmp_path / "s.json", executor=lambda task, root: (0, ""))
    assert r.status == "failed"
    assert "never.txt" in r.detail


def test_force_reruns_fresh_tasks(workspace):
    g, state = load(workspace), workspace / "state.json"
    run(g, workspace, state)
    calls = []
    run(g, workspace, state, targets=["clean"], force=True,
        executor=lambda task, root: calls.append(task.name) or (0, ""))
    assert calls == ["clean"]


def test_unknown_state_version_is_ignored(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({"version": 99, "tasks": {"a": {}}}))
    assert State.load(path).records == {}
