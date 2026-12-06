import pytest

from depsolve.constraint import Constraint
from depsolve.registry import parse_registry
from depsolve.resolver import ResolutionError, resolve
from depsolve.version import Version


def C(text):
    return Constraint.parse(text)


def picked(result):
    return {n: str(v) for n, v in result.selected.items()}


def test_picks_newest_compatible_versions():
    reg = parse_registry({"a": {"1.0.0": {}, "1.1.0": {}, "2.0.0": {}}})
    assert picked(resolve(reg, {"a": C("^1")})) == {"a": "1.1.0"}


def test_backtracks_out_of_a_dead_end():
    reg = parse_registry({
        "app-lib": {"1.0.0": {"shared": "^1"}, "2.0.0": {"shared": "^2"}},
        "other": {"1.0.0": {"shared": "~1.1"}},
        "shared": {"1.0.0": {}, "1.1.5": {}, "2.0.0": {}},
    })
    # newest app-lib needs shared 2, which `other` forbids
    result = resolve(reg, {"app-lib": C("*"), "other": C("*")})
    assert picked(result) == {"app-lib": "1.0.0", "other": "1.0.0", "shared": "1.1.5"}


def test_transitive_backtrack_requires_revisiting_earlier_choice():
    reg = parse_registry({
        "a": {"1.0.0": {"b": "^1"}, "2.0.0": {"b": "^2"}},
        "b": {"1.0.0": {}, "2.0.0": {"c": "^9"}},
        "c": {"1.0.0": {}},
    })
    result = resolve(reg, {"a": C("*")})
    assert picked(result) == {"a": "1.0.0", "b": "1.0.0"}
    assert result.backtracks >= 1


def test_cycles_resolve():
    reg = parse_registry({"x": {"1.0.0": {"y": "^1"}}, "y": {"1.0.0": {"x": "^1"}}})
    result = resolve(reg, {"x": C("^1")})
    assert picked(result) == {"x": "1.0.0", "y": "1.0.0"}
    assert result.lockfile()["packages"]["y"]["dependencies"] == {"x": "1.0.0"}


def test_unsatisfiable_reports_both_sides():
    reg = parse_registry({
        "a": {"1.0.0": {"c": "^2"}},
        "b": {"1.0.0": {"c": "^1"}},
        "c": {"1.0.0": {}, "2.0.0": {}},
    })
    with pytest.raises(ResolutionError) as err:
        resolve(reg, {"a": C("*"), "b": C("*")})
    msg = str(err.value)
    assert "'c'" in msg and "a@1.0.0" in msg and "b@1.0.0" in msg


def test_missing_package_reported():
    reg = parse_registry({"a": {"1.0.0": {"ghost": "^1"}}})
    with pytest.raises(ResolutionError, match="not found"):
        resolve(reg, {"a": C("*")})


def test_lockfile_versions_preferred_when_still_valid():
    reg = parse_registry({"a": {"1.0.0": {}, "1.1.0": {}, "1.2.0": {}}})
    pref = {"a": Version.parse("1.1.0")}
    assert picked(resolve(reg, {"a": C("^1")}, pref)) == {"a": "1.1.0"}
    # a lock that no longer satisfies the manifest is ignored
    assert picked(resolve(reg, {"a": C(">=1.2")}, pref)) == {"a": "1.2.0"}


def test_step_budget_stops_long_searches():
    # a 20-package chain needs at least 20 steps
    reg = parse_registry({f"p{i}": {"1.0.0": {f"p{i + 1}": "^1"} if i < 19 else {}}
                          for i in range(20)})
    with pytest.raises(ResolutionError, match="gave up after 5 steps"):
        resolve(reg, {"p0": C("^1")}, max_steps=5)
    assert len(resolve(reg, {"p0": C("^1")}).selected) == 20
