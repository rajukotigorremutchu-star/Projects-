import json

import pytest

from chunkbench.chunkers import Chunk, parse_strategy
from chunkbench.cli import main
from chunkbench.corpus import Document, Question, load_docs, load_questions
from chunkbench.evaluate import covered_chars, evaluate, evaluate_question, rank_reports


def chunk(start, end, doc="d", index=0, text="x"):
    return Chunk(doc, index, start, end, text)


def test_covered_chars_merges_overlaps_and_clips():
    chunks = [chunk(0, 12), chunk(8, 15), chunk(30, 40), chunk(50, 60)]
    assert covered_chars(10, 35, chunks) == (15 - 10) + (35 - 30)
    assert covered_chars(10, 20, []) == 0


def test_evaluate_question_hit_partial_and_split():
    q = Question("q", "?", "d", "e", 10, 20)
    whole = chunk(5, 25, index=2)
    left, right = chunk(0, 15, index=0), chunk(15, 30, index=1)
    other_doc = chunk(10, 20, doc="z")
    r = evaluate_question(q, [other_doc, whole], [left, right, whole])
    assert r.full_hit and r.coverage == 1.0 and r.rank == 2 and not r.split
    r = evaluate_question(q, [left], [left, right])
    assert not r.full_hit and r.coverage == 0.5 and r.rank == 1 and r.split
    r = evaluate_question(q, [other_doc], [left, right])
    assert r.coverage == 0.0 and r.rank is None


def test_context_words_include_heading_prefix():
    c = Chunk("d", 0, 0, 3, "one two", prefix="A > B")
    q = Question("q", "?", "d", "o", 0, 1)
    assert evaluate_question(q, [c], [c]).context_words == 5


def test_boundary_split_is_caught_by_fixed_but_not_sentence_chunks():
    text = "alpha bravo charlie. delta echo foxtrot golf. hotel india."
    doc = Document("d", text)
    start = text.index("delta")
    q = Question("q", "delta echo foxtrot golf", "d", "delta echo foxtrot golf.", start, start + 24)
    fixed = evaluate(parse_strategy("fixed:size=4"), {"d": doc}, [q], k=1)
    sentence = evaluate(parse_strategy("sentence:size=4"), {"d": doc}, [q], k=1)
    assert fixed.split_rate == 1.0 and fixed.hit_rate == 0.0
    assert sentence.split_rate == 0.0 and sentence.hit_rate == 1.0
    assert [r.label for r in rank_reports([fixed, sentence])] == ["sentence:size=4,overlap=0", "fixed:size=4,overlap=0"]


def test_evaluate_rejects_bad_k(data_dir):
    docs = load_docs(data_dir / "docs")
    qs = load_questions(data_dir / "questions.jsonl", docs)
    with pytest.raises(ValueError):
        evaluate(parse_strategy("heading:size=60"), docs, qs, k=0)


def run(data_dir, *extra):
    return main(["run", "--docs", str(data_dir / "docs"), "--questions", str(data_dir / "questions.jsonl"), *extra])


def test_cli_sample_results_are_stable(data_dir, capsys):
    assert run(data_dir, "--json") == 0
    report = json.loads(capsys.readouterr().out)
    by_label = {s["strategy"]: s for s in report["strategies"]}
    assert report["questions"] == 18 and report["documents"] == 4
    assert [s["strategy"] for s in report["strategies"]][0] == "heading:size=60"
    assert by_label["fixed:size=60,overlap=0"]["hit_rate"] == pytest.approx(12 / 18, abs=1e-4)
    assert by_label["fixed:size=60,overlap=0"]["split_rate"] == pytest.approx(6 / 18, abs=1e-4)
    assert by_label["fixed:size=60,overlap=20"]["hit_rate"] == 1.0
    assert by_label["heading:size=60"]["mean_context_words"] < by_label["fixed:size=60,overlap=20"]["mean_context_words"]


def test_cli_gates(data_dir, capsys):
    assert run(data_dir, "--min-hit", "0.9") == 1
    out = capsys.readouterr().out
    assert "GATE FAILED fixed:size=60,overlap=0: hit rate 67% < 90%" in out
    assert run(data_dir, "--strategy", "heading:size=60", "--min-hit", "0.9", "--max-context", "150") == 0
    assert run(data_dir, "--strategy", "heading:size=60", "--max-context", "100") == 1


def test_cli_bad_input_exits_2(data_dir, tmp_path, capsys):
    assert run(data_dir, "--strategy", "nope:size=3") == 2
    assert main(["run", "--docs", str(tmp_path), "--questions", str(tmp_path / "q.jsonl")]) == 2
    assert "no .md documents" in capsys.readouterr().err
