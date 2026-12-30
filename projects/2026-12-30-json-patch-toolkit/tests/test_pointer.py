import pytest

from jsonpatchkit import pointer
from jsonpatchkit.errors import PointerError

# RFC 6901 section 5 example document.
DOC = {"foo": ["bar", "baz"], "": 0, "a/b": 1, "c%d": 2, "e^f": 3, "g|h": 4,
       "i\\j": 5, "k\"l": 6, " ": 7, "m~n": 8}


@pytest.mark.parametrize("ptr, expected", [
    ("", DOC), ("/foo", ["bar", "baz"]), ("/foo/0", "bar"), ("/", 0),
    ("/a~1b", 1), ("/c%d", 2), ("/e^f", 3), ("/g|h", 4), ("/i\\j", 5),
    ("/k\"l", 6), ("/ ", 7), ("/m~0n", 8),
])
def test_rfc6901_examples(ptr, expected):
    assert pointer.resolve(DOC, ptr) == expected


def test_tilde_one_decoded_before_tilde_zero():
    assert pointer.parse("/~01") == ["~1"]
    assert pointer.format_pointer(["~1", "a/b"]) == "/~01/a~1b"


@pytest.mark.parametrize("bad", ["foo", "/a~2", "/a~", 5])
def test_malformed_pointers(bad):
    with pytest.raises(PointerError):
        pointer.parse(bad)


@pytest.mark.parametrize("ptr", ["/foo/2", "/foo/01", "/foo/-", "/foo/-1", "/missing", "/foo/0/x"])
def test_unresolvable(ptr):
    assert not pointer.exists(DOC, ptr)
    with pytest.raises(PointerError):
        pointer.resolve(DOC, ptr)


def test_array_index_insert_positions():
    assert pointer.array_index("/x/-", "-", 3, allow_end=True) == 3
    assert pointer.array_index("/x/3", "3", 3, allow_end=True) == 3
    with pytest.raises(PointerError):
        pointer.array_index("/x/4", "4", 3, allow_end=True)


def test_parent_of_root_is_an_error():
    with pytest.raises(PointerError):
        pointer.resolve_parent(DOC, "")
