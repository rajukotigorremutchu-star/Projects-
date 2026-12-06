import pytest

from depsolve.version import Version, VersionError


def test_semver_spec_precedence_order():
    texts = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta",
             "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1", "1.0.0"]
    versions = [Version.parse(t) for t in texts]
    assert sorted(reversed(versions)) == versions


def test_build_metadata_ignored_for_equality():
    assert Version.parse("1.2.3+build.7") == Version.parse("1.2.3")
    assert str(Version.parse("v1.2.3-rc.1+sha.abc")) == "1.2.3-rc.1+sha.abc"


def test_numeric_components_compare_numerically():
    assert Version.parse("1.10.0") > Version.parse("1.9.9")


@pytest.mark.parametrize("bad", ["1.2", "01.2.3", "1.2.3-01", "1.2.3-", "a.b.c", ""])
def test_invalid_versions_rejected(bad):
    with pytest.raises(VersionError):
        Version.parse(bad)
