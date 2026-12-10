import random

from linepatch.diff import diff_lines, group_hunks
from linepatch.patch import ALREADY, APPLIED, FAILED, OFFSET, apply_hunks, format_reject


def _hunks(a, b, context=3):
    return group_hunks(diff_lines(a, b), context)


BASE = [f"line {i}\n" for i in range(40)]


def _edited():
    b = list(BASE)
    b[8] = "changed 8\n"
    b[30:31] = ["added a\n", "added b\n"]
    return b


def test_apply_and_reverse_random():
    rng = random.Random(3)
    for _ in range(300):
        a = [rng.choice("abcdef") + "\n" for _ in range(rng.randint(0, 15))]
        b = [rng.choice("abcdef") + "\n" for _ in range(rng.randint(0, 15))]
        for context in (0, 1, 3):
            hunks = _hunks(a, b, context)
            forward = apply_hunks(a, hunks)
            assert forward.ok and forward.lines == b
            assert all(h.status == APPLIED for h in forward.hunks)
            back = apply_hunks(b, hunks, reverse=True)
            assert back.ok and back.lines == a


def test_offset_when_lines_were_added_above():
    hunks = _hunks(BASE, _edited())
    target = ["header 1\n", "header 2\n"] + BASE
    result = apply_hunks(target, hunks)
    assert result.ok
    assert result.lines == ["header 1\n", "header 2\n"] + _edited()
    assert [(h.status, h.offset) for h in result.hunks] == [(OFFSET, 2), (OFFSET, 2)]


def test_offset_limit_respected():
    hunks = _hunks(BASE, _edited())
    target = ["pad\n"] * 10 + BASE
    result = apply_hunks(target, hunks, max_offset=5)
    assert [h.status for h in result.hunks] == [FAILED, FAILED]


def test_already_applied_is_not_a_failure():
    hunks = _hunks(BASE, _edited())
    result = apply_hunks(_edited(), hunks)
    assert result.ok
    assert [h.status for h in result.hunks] == [ALREADY, ALREADY]
    assert result.lines == _edited()


def test_conflict_reports_failed_hunk_and_applies_others():
    hunks = _hunks(BASE, _edited())
    target = list(BASE)
    target[9] = "someone else edited 9\n"  # inside hunk 1's context
    result = apply_hunks(target, hunks)
    assert not result.ok
    assert [h.status for h in result.hunks] == [FAILED, APPLIED]
    assert "added a\n" in result.lines
    reject = format_reject(hunks, result.hunks)
    assert reject.startswith("@@ -6,7 +6,7 @@")
    assert "+changed 8" in reject


def test_does_not_match_a_region_already_rewritten():
    a = ["x\n", "x\n", "x\n"]
    b = ["y\n", "x\n", "y\n"]
    hunks = _hunks(a, b, context=0)
    assert len(hunks) == 2
    result = apply_hunks(a, hunks)
    assert result.ok and result.lines == b
