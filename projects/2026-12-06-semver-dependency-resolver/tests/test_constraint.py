import pytest

from depsolve.constraint import Constraint, ConstraintError
from depsolve.version import Version


def allows(rng, v):
    return Constraint.parse(rng).allows(Version.parse(v))


@pytest.mark.parametrize("rng,yes,no", [
    ("^1.2.3", ["1.2.3", "1.9.0"], ["1.2.2", "2.0.0"]),
    ("^0.2.3", ["0.2.9"], ["0.3.0"]),
    ("^0.0.3", ["0.0.3"], ["0.0.4"]),
    ("^1.2", ["1.2.0", "1.99.0"], ["2.0.0"]),
    ("~1.2.3", ["1.2.9"], ["1.3.0"]),
    ("~1.2", ["1.2.0"], ["1.3.0"]),
    ("1.x", ["1.0.0", "1.9.9"], ["2.0.0"]),
    ("0.3.x", ["0.3.1"], ["0.4.0"]),
    (">=1.0 <2", ["1.0.0", "1.5.0"], ["2.0.0", "0.9.9"]),
    (">= 1.0.0, < 2.0.0", ["1.5.0"], ["2.0.0"]),
    ("> 1.2", ["1.3.0"], ["1.2.9"]),
    ("<=1.2", ["1.2.9"], ["1.3.0"]),
    ("=1.2.3", ["1.2.3"], ["1.2.4"]),
    ("1.x || >=3.0.0", ["1.4.0", "3.2.0"], ["2.1.0"]),
    ("*", ["0.0.1", "9.0.0"], []),
])
def test_ranges(rng, yes, no):
    for v in yes:
        assert allows(rng, v), (rng, v)
    for v in no:
        assert not allows(rng, v), (rng, v)


def test_prereleases_need_explicit_opt_in():
    assert not allows("^1.2.0", "1.3.0-beta.1")
    assert not allows("<2.0.0", "2.0.0-rc.1")
    assert allows(">=1.3.0-beta.0", "1.3.0-beta.1")
    # opt-in only covers the same major.minor.patch
    assert not allows(">=1.3.0-beta.0", "1.4.0-beta.1")


def test_filter_returns_newest_first():
    vs = [Version.parse(v) for v in ["1.0.0", "1.4.0", "2.0.0", "1.2.0"]]
    assert [str(v) for v in Constraint.parse("^1").filter(vs)] == ["1.4.0", "1.2.0", "1.0.0"]


@pytest.mark.parametrize("bad", ["^abc", ">=1.2.3.4", "1.0.0 ||", "~>1.0"])
def test_bad_ranges(bad):
    with pytest.raises(ConstraintError):
        Constraint.parse(bad)
