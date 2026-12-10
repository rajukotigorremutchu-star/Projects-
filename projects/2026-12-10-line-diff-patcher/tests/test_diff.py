import functools
import random

import pytest

from linepatch.diff import DELETE, EQUAL, INSERT, diff_lines, group_hunks, split_lines


def _lcs(a, b):
    @functools.lru_cache(maxsize=None)
    def go(i, j):
        if i == len(a) or j == len(b):
            return 0
        if a[i] == b[j]:
            return 1 + go(i + 1, j + 1)
        return max(go(i + 1, j), go(i, j + 1))

    return go(0, 0)


def test_split_lines_keeps_terminators():
    assert split_lines("a\r\nb\nc") == ["a\r\n", "b\n", "c"]


def test_identical_inputs_have_no_changes():
    lines = ["x\n", "y\n"]
    assert all(e.tag == EQUAL for e in diff_lines(lines, lines))
    assert group_hunks(diff_lines(lines, lines)) == []


@pytest.mark.parametrize("a,b", [([], ["a"]), (["a"], []), ([], [])])
def test_empty_sides(a, b):
    edits = diff_lines(a, b)
    assert [e.line for e in edits if e.tag != INSERT] == a
    assert [e.line for e in edits if e.tag != DELETE] == b


def test_random_scripts_rebuild_both_sides_and_are_minimal():
    rng = random.Random(7)
    for _ in range(400):
        a = tuple(rng.choice("abcd") for _ in range(rng.randint(0, 10)))
        b = tuple(rng.choice("abcd") for _ in range(rng.randint(0, 10)))
        edits = diff_lines(a, b)
        assert [e.line for e in edits if e.tag != INSERT] == list(a)
        assert [e.line for e in edits if e.tag != DELETE] == list(b)
        changes = sum(e.tag != EQUAL for e in edits)
        assert changes == len(a) + len(b) - 2 * _lcs(a, b)


def test_missing_final_newline_is_a_change():
    edits = diff_lines(["a\n", "b"], ["a\n", "b\n"])
    assert [e.tag for e in edits] == [EQUAL, DELETE, INSERT]


def test_hunks_merge_when_gap_is_within_twice_context():
    a = [f"{i}\n" for i in range(20)]
    b = list(a)
    b[5] = "X\n"
    b[11] = "Y\n"  # 5 equal lines between changes
    assert len(group_hunks(diff_lines(a, b), context=3)) == 1
    assert len(group_hunks(diff_lines(a, b), context=2)) == 2


def test_hunk_header_numbers():
    a = [f"{i}\n" for i in range(10)]
    b = a[:4] + ["new\n"] + a[4:]
    (hunk,) = group_hunks(diff_lines(a, b), context=1)
    assert (hunk.old_start, hunk.old_len, hunk.new_start, hunk.new_len) == (4, 2, 4, 3)
    (bare,) = group_hunks(diff_lines(a, b), context=0)
    # zero-length old side: start is the line the insertion follows
    assert (bare.old_start, bare.old_len, bare.new_start, bare.new_len) == (4, 0, 5, 1)


def test_negative_context_rejected():
    with pytest.raises(ValueError):
        group_hunks([], context=-1)
