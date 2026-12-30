"""RFC 6901 JSON Pointer: parse, format, resolve.

A pointer is "" (the whole document) or a sequence of "/token" parts where
"~1" stands for "/" and "~0" for "~". Array tokens must be "0" or a number
without leading zeros; "-" names the slot after the last element and only
makes sense for an add.
"""

import re

from jsonpatchkit.errors import PointerError

_INDEX = re.compile(r"0|[1-9][0-9]*")
_BAD_ESCAPE = re.compile(r"~(?![01])")


def parse(pointer):
    """Return the list of unescaped reference tokens in ``pointer``."""
    if not isinstance(pointer, str):
        raise PointerError(pointer, "pointer must be a string")
    if pointer == "":
        return []
    if not pointer.startswith("/"):
        raise PointerError(pointer, "pointer must be empty or start with '/'")
    tokens = []
    for raw in pointer[1:].split("/"):
        if _BAD_ESCAPE.search(raw):
            raise PointerError(pointer, f"bad escape in token {raw!r} (only ~0 and ~1 are allowed)")
        # ~1 must be decoded before ~0, otherwise "~01" would become "/".
        tokens.append(raw.replace("~1", "/").replace("~0", "~"))
    return tokens


def escape(token):
    return str(token).replace("~", "~0").replace("/", "~1")


def format_pointer(tokens):
    """Inverse of :func:`parse`."""
    return "".join("/" + escape(t) for t in tokens)


def array_index(pointer, token, length, allow_end=False):
    """Turn ``token`` into an index for a list of ``length`` items.

    ``allow_end`` permits ``"-"`` and ``length`` itself (insert position).
    """
    if token == "-":
        if allow_end:
            return length
        raise PointerError(pointer, "'-' refers to a nonexistent element")
    if not _INDEX.fullmatch(token):
        raise PointerError(pointer, f"array index {token!r} is not a non-negative integer without leading zeros")
    index = int(token)
    limit = length if allow_end else length - 1
    if index > limit:
        raise PointerError(pointer, f"array index {index} out of range (length {length})")
    return index


def resolve(doc, pointer):
    """Return the value ``pointer`` refers to in ``doc``."""
    node = doc
    for token in parse(pointer):
        node = _child(node, token, pointer)
    return node


def resolve_parent(doc, pointer):
    """Return ``(container, last_token)`` for a non-root pointer."""
    tokens = parse(pointer)
    if not tokens:
        raise PointerError(pointer, "the document root has no parent")
    node = doc
    for token in tokens[:-1]:
        node = _child(node, token, pointer)
    if not isinstance(node, (dict, list)):
        raise PointerError(pointer, f"parent is a {type_name(node)}, not an object or array")
    return node, tokens[-1]


def exists(doc, pointer):
    try:
        resolve(doc, pointer)
    except PointerError:
        return False
    return True


def _child(node, token, pointer):
    if isinstance(node, dict):
        if token not in node:
            raise PointerError(pointer, f"member {token!r} not found")
        return node[token]
    if isinstance(node, list):
        return node[array_index(pointer, token, len(node))]
    raise PointerError(pointer, f"cannot descend into a {type_name(node)} with token {token!r}")


def type_name(value):
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return type(value).__name__
