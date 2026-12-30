"""Generate a JSON Patch that turns one document into another.

Objects are compared key by key (removed keys, then changed keys, then new
keys, each in sorted order so output is deterministic). Arrays are aligned
with a longest-common-subsequence edit script, so inserting one element at
the front costs one ``add`` instead of a ``replace`` for every element.
A deleted element that sits opposite an inserted one is diffed in place,
which keeps edits inside an array of objects small.

With ``guard=True`` every ``remove`` and ``replace`` is preceded by a
``test`` of the value being overwritten. Applied to a document that changed
in the meantime, the guarded patch fails instead of silently clobbering the
newer value.
"""

from jsonpatchkit.patch import json_equal
from jsonpatchkit.pointer import escape


def diff(source, target, guard=False):
    ops = []
    _diff(source, target, "", ops, guard)
    return ops


def _diff(a, b, path, ops, guard):
    if json_equal(a, b):
        return
    if isinstance(a, dict) and isinstance(b, dict):
        _diff_objects(a, b, path, ops, guard)
    elif isinstance(a, list) and isinstance(b, list):
        _diff_arrays(a, b, path, ops, guard)
    else:
        _replace(a, b, path, ops, guard)


def _replace(old, new, path, ops, guard):
    if guard:
        ops.append({"op": "test", "path": path, "value": old})
    ops.append({"op": "replace", "path": path, "value": new})


def _remove(old, path, ops, guard):
    if guard:
        ops.append({"op": "test", "path": path, "value": old})
    ops.append({"op": "remove", "path": path})


def _diff_objects(a, b, path, ops, guard):
    for key in sorted(a.keys() - b.keys()):
        _remove(a[key], f"{path}/{escape(key)}", ops, guard)
    for key in sorted(a.keys() & b.keys()):
        _diff(a[key], b[key], f"{path}/{escape(key)}", ops, guard)
    for key in sorted(b.keys() - a.keys()):
        ops.append({"op": "add", "path": f"{path}/{escape(key)}", "value": b[key]})


def edit_script(a, b):
    """LCS alignment of two lists as a list of ("keep"|"del"|"ins", item)."""
    n, m = len(a), len(b)
    # lcs[i][j] = LCS length of a[i:] and b[j:]
    lcs = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if json_equal(a[i], b[j]):
                lcs[i][j] = lcs[i + 1][j + 1] + 1
            else:
                lcs[i][j] = max(lcs[i + 1][j], lcs[i][j + 1])
    script, i, j = [], 0, 0
    while i < n and j < m:
        if json_equal(a[i], b[j]):
            script.append(("keep", a[i]))
            i += 1
            j += 1
        elif lcs[i + 1][j] >= lcs[i][j + 1]:
            script.append(("del", a[i]))
            i += 1
        else:
            script.append(("ins", b[j]))
            j += 1
    script.extend(("del", x) for x in a[i:])
    script.extend(("ins", y) for y in b[j:])
    return script


def _diff_arrays(a, b, path, ops, guard):
    index = 0  # position in the array as it looks after the ops so far
    dels, ins = [], []

    def flush():
        nonlocal index
        paired = min(len(dels), len(ins))
        for old, new in zip(dels[:paired], ins[:paired]):
            _diff(old, new, f"{path}/{index}", ops, guard)
            index += 1
        for old in dels[paired:]:
            _remove(old, f"{path}/{index}", ops, guard)
        for new in ins[paired:]:
            ops.append({"op": "add", "path": f"{path}/{index}", "value": new})
            index += 1
        dels.clear()
        ins.clear()

    for kind, item in edit_script(a, b):
        if kind == "keep":
            flush()
            index += 1
        elif kind == "del":
            dels.append(item)
        else:
            ins.append(item)
    flush()


def summarize(patch):
    """Count ops by name, in RFC order, skipping zero counts."""
    counts = {}
    for op in patch:
        counts[op["op"]] = counts.get(op["op"], 0) + 1
    order = ("add", "remove", "replace", "move", "copy", "test")
    return {name: counts[name] for name in order if name in counts}
