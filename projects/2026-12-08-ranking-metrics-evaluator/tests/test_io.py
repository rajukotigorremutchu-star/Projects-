import pytest

from rankeval.io import FormatError, parse_qrels, parse_run, rank_documents


def write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_qrels_ignores_comments_and_blank_lines(tmp_path):
    path = write(tmp_path, "q.tsv", "# header\n\nq1 d1 2\nq1\td2\t0\nq2 d1 1\n")
    assert parse_qrels(path) == {"q1": {"d1": 2, "d2": 0}, "q2": {"d1": 1}}


@pytest.mark.parametrize(
    "text, message",
    [
        ("q1 d1\n", "expected 3 fields"),
        ("q1 d1 high\n", "not an integer"),
        ("q1 d1 -1\n", ">= 0"),
        ("q1 d1 1\nq1 d1 2\n", "duplicate judgment"),
    ],
)
def test_parse_qrels_errors_carry_line_numbers(tmp_path, text, message):
    path = write(tmp_path, "q.tsv", text)
    with pytest.raises(FormatError, match=message) as info:
        parse_qrels(path)
    assert "q.tsv:" in str(info.value)


def test_run_ranking_is_independent_of_line_order(tmp_path):
    one = write(tmp_path, "a.tsv", "q1 d2 0.5\nq1 d1 0.9\nq1 d3 0.5\n")
    two = write(tmp_path, "b.tsv", "q1 d3 0.5\nq1 d2 0.5\nq1 d1 0.9\n")
    assert parse_run(one) == parse_run(two) == {"q1": ["d1", "d2", "d3"]}


def test_run_duplicate_doc_keeps_highest_score(tmp_path):
    path = write(tmp_path, "r.tsv", "q1 d1 0.1\nq1 d2 0.5\nq1 d1 0.9\n")
    assert parse_run(path) == {"q1": ["d1", "d2"]}


@pytest.mark.parametrize("score", ["abc", "nan"])
def test_run_rejects_bad_scores(tmp_path, score):
    path = write(tmp_path, "r.tsv", f"q1 d1 {score}\n")
    with pytest.raises(FormatError):
        parse_run(path)


def test_rank_documents_tie_break():
    assert rank_documents({"b": 1.0, "a": 1.0, "c": 2.0}) == ["c", "a", "b"]
