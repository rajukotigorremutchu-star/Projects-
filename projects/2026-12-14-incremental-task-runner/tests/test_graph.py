import pytest

from dagrun.graph import GraphError, TaskGraph


def diamond(**durations):
    return TaskGraph.from_dicts([
        {"name": "a", "duration": durations.get("a", 1)},
        {"name": "b", "deps": ["a"], "duration": durations.get("b", 1)},
        {"name": "c", "deps": ["a"], "duration": durations.get("c", 1)},
        {"name": "d", "deps": ["b", "c"], "duration": durations.get("d", 1)},
    ])


def test_topological_order_is_deterministic_and_respects_deps():
    g = diamond()
    order = g.topological_order()
    assert order == ["a", "b", "c", "d"]
    for name, task in g.tasks.items():
        assert all(order.index(d) < order.index(name) for d in task.deps)


def test_targets_select_only_needed_tasks():
    assert diamond().topological_order(["c"]) == ["a", "c"]


def test_levels_group_parallel_tasks():
    assert diamond().levels() == [["a"], ["b", "c"], ["d"]]


def test_critical_path_follows_longest_chain():
    path, total = diamond(c=5).critical_path()
    assert path == ["a", "c", "d"]
    assert total == 7


def test_empty_graph():
    g = TaskGraph.from_dicts([])
    assert g.topological_order() == []
    assert g.levels() == []
    assert g.critical_path() == ([], 0.0)


def test_cycle_is_reported_as_closed_path():
    with pytest.raises(GraphError) as exc:
        TaskGraph.from_dicts([
            {"name": "x", "deps": ["z"]},
            {"name": "y", "deps": ["x"]},
            {"name": "z", "deps": ["y"]},
        ])
    (problem,) = exc.value.problems
    assert problem == "dependency cycle: x -> y -> z -> x"


@pytest.mark.parametrize(
    "items, expected",
    [
        ([{"name": "a", "deps": ["ghost"]}], "unknown dependency 'ghost'"),
        ([{"name": "a"}, {"name": "a"}], "defined more than once"),
        ([{"command": []}], "missing or empty 'name'"),
        ([{"name": "a", "cmd": []}], "unknown field(s) ['cmd']"),
        ([{"name": "a", "duration": -1}], "non-negative"),
        ([{"name": "a", "outputs": ["o"]}, {"name": "b", "outputs": ["o"]}], "produced by both"),
        ([{"name": "a", "outputs": ["o"]}, {"name": "b", "inputs": ["o"]}], "does not depend on it"),
    ],
)
def test_invalid_definitions(items, expected):
    with pytest.raises(GraphError) as exc:
        TaskGraph.from_dicts(items)
    assert any(expected in p for p in exc.value.problems), exc.value.problems


def test_reading_an_output_through_an_indirect_dep_is_allowed():
    TaskGraph.from_dicts([
        {"name": "a", "outputs": ["o"]},
        {"name": "b", "deps": ["a"]},
        {"name": "c", "deps": ["b"], "inputs": ["o"]},
    ])


def test_all_problems_reported_at_once(workspace):
    with pytest.raises(GraphError) as exc:
        TaskGraph.load(workspace / "cyclic.json")
    assert len(exc.value.problems) == 2


def test_unknown_target():
    with pytest.raises(GraphError):
        diamond().topological_order(["nope"])
