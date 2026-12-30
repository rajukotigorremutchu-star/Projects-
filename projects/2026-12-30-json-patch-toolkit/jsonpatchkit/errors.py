"""Error types shared by the pointer, patch and diff modules."""


class PointerError(ValueError):
    """A JSON Pointer is malformed or does not resolve in a document."""

    def __init__(self, pointer, message):
        super().__init__(f"{pointer!r}: {message}")
        self.pointer = pointer
        self.reason = message


class PatchError(ValueError):
    """A patch operation is invalid or failed. ``index`` is the op's position."""

    def __init__(self, index, op, message):
        name = op.get("op", "?") if isinstance(op, dict) else "?"
        super().__init__(f"op #{index} ({name}): {message}")
        self.index = index
        self.op = op
        self.reason = message


class TestFailed(PatchError):
    """A ``test`` op compared unequal. The whole patch is rejected."""

    __test__ = False  # not a pytest class
