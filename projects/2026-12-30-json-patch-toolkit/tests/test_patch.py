import pytest

from jsonpatchkit.errors import PatchError, TestFailed
from jsonpatchkit.patch import apply_patch, json_equal

# Examples from RFC 6902 appendix A: (document, patch, expected)
RFC_CASES = [
    ({"foo": "bar"}, [{"op": "add", "path": "/baz", "value": "qux"}], {"baz": "qux", "foo": "bar"}),
    ({"foo": ["bar", "baz"]}, [{"op": "add", "path": "/foo/1", "value": "qux"}], {"foo": ["bar", "qux", "baz"]}),
    ({"baz": "qux", "foo": "bar"}, [{"op": "remove", "path": "/baz"}], {"foo": "bar"}),
    ({"foo": ["bar", "qux", "baz"]}, [{"op": "remove", "path": "/foo/1"}], {"foo": ["bar", "baz"]}),
    ({"baz": "qux", "foo": "bar"}, [{"op": "replace", "path": "/baz", "value": "boo"}], {"baz": "boo", "foo": "bar"}),
    ({"foo": {"bar": "baz", "waldo": "fred"}, "qux": {"corge": "grault"}},
     [{"op": "move", "from": "/foo/waldo", "path": "/qux/thud"}],
     {"foo": {"bar": "baz"}, "qux": {"corge": "grault", "thud": "fred"}}),
    ({"foo": ["all", "grass", "cows", "eat"]}, [{"op": "move", "from": "/foo/1", "path": "/foo/3"}],
     {"foo": ["all", "cows", "eat", "grass"]}),
    ({"foo": "bar"}, [{"op": "add", "path": "/child", "value": {"grandchild": {}}}],
     {"foo": "bar", "child": {"grandchild": {}}}),
    ({"foo": "bar"}, [{"op": "add", "path": "/baz", "value": "qux", "xyz": 123}], {"foo": "bar", "baz": "qux"}),
    ({"foo": ["bar"]}, [{"op": "add", "path": "/foo/-", "value": ["abc", "def"]}], {"foo": ["bar", ["abc", "def"]]}),
    ({"/": 9, "~1": 10}, [{"op": "test", "path": "/~01", "value": 10}], {"/": 9, "~1": 10}),
    ({"baz": "qux", "foo": ["a", 2, "c"]},
     [{"op": "test", "path": "/baz", "value": "qux"}, {"op": "test", "path": "/foo/1", "value": 2}],
     {"baz": "qux", "foo": ["a", 2, "c"]}),
]


@pytest.mark.parametrize("doc, patch, expected", RFC_CASES)
def test_rfc6902_appendix(doc, patch, expected):
    assert apply_patch(doc, patch) == expected


@pytest.mark.parametrize("doc, patch", [
    ({"foo": "bar"}, [{"op": "add", "path": "/baz/bat", "value": "qux"}]),  # A.12 missing parent
    ({"/": 9, "~1": 10}, [{"op": "test", "path": "/~01", "value": "10"}]),  # A.15 string vs number
    ({"foo": ["bar", "baz"]}, [{"op": "add", "path": "/foo/3", "value": 1}]),
    ({"foo": 1}, [{"op": "remove", "path": "/bar"}]),
    ({"foo": 1}, [{"op": "replace", "path": "/bar", "value": 2}]),
    ({"foo": {"a": 1}}, [{"op": "move", "from": "/foo", "path": "/foo/a/b"}]),
    ({"foo": 1}, [{"op": "remove", "path": ""}]),
])
def test_failing_ops(doc, patch):
    with pytest.raises(PatchError):
        apply_patch(doc, patch)


@pytest.mark.parametrize("patch, reason", [
    ({"op": "add"}, "a patch must be"),
    ([{"op": "frobnicate", "path": "/a"}], "unknown op"),
    ([{"op": "add", "path": "/a"}], "missing 'value'"),
    ([{"op": "move", "path": "/a"}], "missing 'from'"),
    ([{"op": "add", "path": "a", "value": 1}], "bad 'path'"),
    (["add"], "must be an object"),
])
def test_validation_runs_before_any_op(patch, reason):
    with pytest.raises(PatchError, match=reason):
        apply_patch({"a": 1}, patch)


def test_null_value_is_present():
    assert apply_patch({}, [{"op": "add", "path": "/a", "value": None}]) == {"a": None}


def test_failure_leaves_input_untouched_and_names_the_op():
    doc = {"items": [1, 2], "n": 1}
    patch = [{"op": "add", "path": "/items/-", "value": 3},
             {"op": "test", "path": "/n", "value": 2}]
    with pytest.raises(TestFailed) as info:
        apply_patch(doc, patch)
    assert info.value.index == 1
    assert doc == {"items": [1, 2], "n": 1}


def test_added_values_are_copied():
    value = {"x": [1]}
    result = apply_patch({}, [{"op": "add", "path": "/a", "value": value},
                              {"op": "copy", "from": "/a", "path": "/b"}])
    result["a"]["x"].append(2)
    assert value == {"x": [1]} and result["b"] == {"x": [1]}


def test_root_add_and_replace():
    assert apply_patch({"a": 1}, [{"op": "add", "path": "", "value": [1]}]) == [1]
    assert apply_patch({"a": 1}, [{"op": "replace", "path": "", "value": 7}]) == 7


def test_move_to_same_path_is_a_noop_but_source_must_exist():
    assert apply_patch({"a": 1}, [{"op": "move", "from": "/a", "path": "/a"}]) == {"a": 1}
    with pytest.raises(PatchError):
        apply_patch({"a": 1}, [{"op": "move", "from": "/b", "path": "/b"}])


@pytest.mark.parametrize("a, b, equal", [
    (1, 1.0, True), (True, 1, False), (False, 0, False), (None, False, False),
    ({"a": [1, {"b": 2}]}, {"a": [1.0, {"b": 2}]}, True), ([1, 2], [2, 1], False),
    ({"a": 1}, {"a": 1, "b": None}, False), ("1", 1, False),
])
def test_json_equal(a, b, equal):
    assert json_equal(a, b) is equal
