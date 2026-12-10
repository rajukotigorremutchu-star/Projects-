import difflib
import random

import pytest

from linepatch.diff import split_lines
from linepatch.unified import (
    NO_NEWLINE,
    PatchParseError,
    format_file_patch,
    parse_patch,
    unified_diff,
)


def test_matches_difflib_when_files_end_with_newline():
    a = split_lines("one\ntwo\nthree\nfour\nfive\nsix\nseven\neight\n")
    b = split_lines("one\n2\nthree\nfour\nfive\nsix\nseven\neight\nnine\n")
    expected = "".join(difflib.unified_diff(a, b, "a/f", "b/f", n=2))
    assert unified_diff(a, b, "a/f", "b/f", context=2) == expected


def test_no_newline_marker_written_and_parsed():
    text = unified_diff(["a\n", "b"], ["a\n", "c"], context=1)
    assert NO_NEWLINE in text
    (fp,) = parse_patch(text)
    assert fp.hunks[0].new_lines() == ["a\n", "c"]


def test_round_trip_random():
    rng = random.Random(11)
    for _ in range(300):
        def make():
            lines = [rng.choice(["a\n", "b\n", "c\n"]) for _ in range(rng.randint(0, 8))]
            if lines and rng.random() < 0.3:
                lines[-1] = lines[-1].rstrip("\n")
            return lines

        a, b = make(), make()
        text = unified_diff(a, b, context=rng.randint(0, 3))
        if text:
            assert format_file_patch(parse_patch(text)[0]) == text


def test_parse_ignores_git_preamble_and_timestamps():
    text = (
        "diff --git a/x b/x\nindex 1..2 100644\n"
        "--- a/x\t2026-12-10 10:00:00\n+++ b/x\t2026-12-10 10:01:00\n"
        "@@ -1 +1 @@\n-old\n+new\n"
    )
    (fp,) = parse_patch(text)
    assert (fp.old_path, fp.new_path) == ("a/x", "b/x")
    assert fp.stats() == (1, 1)


def test_count_mismatch_reports_line():
    with pytest.raises(PatchParseError) as err:
        parse_patch("--- a\n+++ b\n@@ -1,2 +1,2 @@\n-x\n+y\n")
    assert "counts" in str(err.value)


@pytest.mark.parametrize(
    "text",
    [
        "@@ -1 +1 @@\n-a\n+b\n",
        "--- a\nnot plus\n",
        "--- a\n+++ b\n@@ bogus @@\n",
        "--- a\n+++ b\n@@ -1 +1 @@\n?x\n",
    ],
)
def test_malformed_patches(text):
    with pytest.raises(PatchParseError):
        parse_patch(text)


def test_creation_and_deletion_flags(data_dir):
    patches = parse_patch((data_dir / "release.patch").read_text())
    assert [p.is_creation for p in patches] == [False, False, True]
    assert not any(p.is_deletion for p in patches)
