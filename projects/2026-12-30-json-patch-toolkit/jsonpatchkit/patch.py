"""RFC 6902 JSON Patch: validate and apply a list of operations atomically.

``apply_patch`` never mutates its input. It works on a deep copy and returns
the result only if every operation succeeds, so a failing ``test`` or a bad
path halfway through leaves the caller's document untouched.
"""

import copy

from jsonpatchkit import pointer as ptr
from jsonpatchkit.errors import PatchError, PointerError, TestFailed

OPS = ("add", "remove", "replace", "move", "copy", "test")
_NEEDS_VALUE = {"add", "replace", "test"}
_NEEDS_FROM = {"move", "copy"}


def json_equal(a, b):
    """Equality under JSON semantics.

    Python says ``True == 1`` and ``1 == 1.0``. JSON says booleans and
    numbers are different types, while 1 and 1.0 are the same number.
    """
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(json_equal(x, y) for x, y in zip(a, b))
    if type(a) is not type(b):
        return False
    return a == b


def validate(patch):
    """Check the shape of every op before anything is applied."""
    if not isinstance(patch, list):
        raise PatchError(-1, {}, "a patch must be a JSON array of operations")
    for i, op in enumerate(patch):
        if not isinstance(op, dict):
            raise PatchError(i, op, "operation must be an object")
        name = op.get("op")
        if name not in OPS:
            raise PatchError(i, op, f"unknown op {name!r}; expected one of {', '.join(OPS)}")
        for member in ("path",) + (("from",) if name in _NEEDS_FROM else ()):
            if member not in op:
                raise PatchError(i, op, f"missing {member!r}")
            try:
                ptr.parse(op[member])
            except PointerError as exc:
                raise PatchError(i, op, f"bad {member!r}: {exc.reason}") from None
        if name in _NEEDS_VALUE and "value" not in op:
            raise PatchError(i, op, "missing 'value'")


def apply_patch(doc, patch):
    """Return a new document with ``patch`` applied. Raises PatchError."""
    validate(patch)
    result = copy.deepcopy(doc)
    for i, op in enumerate(patch):
        try:
            result = _apply_op(result, op)
        except PointerError as exc:
            raise PatchError(i, op, exc.reason) from None
        except _OpError as exc:
            cls = TestFailed if exc.is_test else PatchError
            raise cls(i, op, str(exc)) from None
    return result


class _OpError(Exception):
    def __init__(self, message, is_test=False):
        super().__init__(message)
        self.is_test = is_test


def _apply_op(doc, op):
    name, path = op["op"], op["path"]
    if name == "add":
        return _add(doc, path, copy.deepcopy(op["value"]))
    if name == "remove":
        doc, _ = _remove(doc, path)
        return doc
    if name == "replace":
        ptr.resolve(doc, path)  # target must exist
        if path == "":
            return copy.deepcopy(op["value"])
        parent, token = ptr.resolve_parent(doc, path)
        key = ptr.array_index(path, token, len(parent)) if isinstance(parent, list) else token
        parent[key] = copy.deepcopy(op["value"])
        return doc
    if name == "move":
        src = op["from"]
        if src == path:
            ptr.resolve(doc, src)
            return doc
        if path.startswith(src + "/"):
            raise _OpError(f"cannot move {src!r} into its own child {path!r}")
        doc, value = _remove(doc, src)
        return _add(doc, path, value)
    if name == "copy":
        value = copy.deepcopy(ptr.resolve(doc, op["from"]))
        return _add(doc, path, value)
    # test
    actual = ptr.resolve(doc, path)
    if not json_equal(actual, op["value"]):
        raise _OpError(f"value at {path!r} is {actual!r}, expected {op['value']!r}", is_test=True)
    return doc


def _add(doc, path, value):
    if path == "":
        return value
    parent, token = ptr.resolve_parent(doc, path)
    if isinstance(parent, list):
        parent.insert(ptr.array_index(path, token, len(parent), allow_end=True), value)
    else:
        parent[token] = value
    return doc


def _remove(doc, path):
    if path == "":
        raise _OpError("cannot remove the document root")
    parent, token = ptr.resolve_parent(doc, path)
    if isinstance(parent, list):
        value = parent.pop(ptr.array_index(path, token, len(parent)))
    else:
        if token not in parent:
            raise _OpError(f"member {token!r} not found")
        value = parent.pop(token)
    return doc, value
