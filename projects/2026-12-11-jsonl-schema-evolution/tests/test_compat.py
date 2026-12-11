import pytest

from schemaevo.compat import RULES, breaking, compare, summarize
from schemaevo.infer import infer_schema


def kinds(old, new):
    return {(c.path, c.kind) for c in compare(infer_schema(old), infer_schema(new))}


def test_identical_schemas_have_no_changes():
    recs = [{"a": 1, "b": {"c": "x"}}]
    assert compare(infer_schema(recs), infer_schema(recs)) == []


def test_added_fields_required_vs_optional():
    assert kinds([{"a": 1}], [{"a": 1, "b": 2}]) == {("b", "added_required")}
    assert kinds([{"a": 1}], [{"a": 1, "b": 2}, {"a": 3}]) == {("b", "added_optional")}


def test_removed_fields_required_vs_optional():
    assert kinds([{"a": 1, "b": 2}], [{"a": 1}]) == {("b", "removed_required")}
    assert kinds([{"a": 1, "b": 2}, {"a": 1}], [{"a": 1}]) == {("b", "removed_optional")}


def test_descendants_of_added_object_are_not_repeated():
    assert kinds([{"a": 1}], [{"a": 1, "s": {"x": 1, "y": [1]}}]) == {("s", "added_required")}


def test_type_widened_narrowed_changed():
    assert kinds([{"a": 1}], [{"a": 1.5}]) == {("a", "type_widened")}
    assert kinds([{"a": 1.5}], [{"a": 1}]) == {("a", "type_narrowed")}
    assert kinds([{"a": 1}], [{"a": "1"}]) == {("a", "type_changed")}
    assert kinds([{"a": "x"}], [{"a": "x"}, {"a": True}]) == {("a", "type_widened")}


def test_null_only_field_is_not_a_type_change():
    assert kinds([{"a": None}], [{"a": None}, {"a": 1}]) == set()


def test_nullability_and_requiredness_changes():
    assert kinds([{"a": 1}], [{"a": None}, {"a": 1}]) == {("a", "became_nullable")}
    assert kinds([{"a": None}, {"a": 1}], [{"a": 1}]) == {("a", "became_non_nullable")}
    assert kinds([{"a": 1, "b": 1}], [{"a": 1}, {"a": 1, "b": 1}]) == {("b", "became_optional")}
    assert kinds([{"a": 1}, {"a": 1, "b": 1}], [{"a": 1, "b": 1}]) == {("b", "became_required")}


@pytest.mark.parametrize("kind", sorted(RULES))
def test_breaking_respects_rule_table(kind):
    from schemaevo.compat import _make

    change = _make("p", kind)
    backward_ok, forward_ok, _ = RULES[kind]
    assert (change in breaking([change], "backward")) == (not backward_ok)
    assert (change in breaking([change], "forward")) == (not forward_ok)
    assert (change in breaking([change], "full")) == (not (backward_ok and forward_ok))
    assert breaking([change], "none") == []


def test_unknown_mode_raises():
    with pytest.raises(ValueError):
        breaking([], "sideways")


def test_summarize():
    changes = compare(infer_schema([{"a": 1}]), infer_schema([{"a": 1.5, "b": 1}]))
    assert summarize(changes) == {"changes": 2, "backward": False, "forward": False, "full": False}
