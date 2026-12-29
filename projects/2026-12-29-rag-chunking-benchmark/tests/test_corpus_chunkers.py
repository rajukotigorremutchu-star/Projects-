import json
import re

import pytest

from chunkbench.chunkers import (
    heading_sections,
    parse_strategy,
    sentence_spans,
)
from chunkbench.corpus import CorpusError, Document, load_docs, load_questions, locate
from chunkbench.retrieve import BM25Index, tokenize

ALL_SPECS = ["fixed:size=5,overlap=2", "fixed:size=7", "sentence:size=6", "sentence:size=9,overlap=1", "heading:size=8"]


@pytest.mark.parametrize("spec", ALL_SPECS)
def test_chunk_offsets_match_text_and_cover_every_word(spec, sample_text):
    doc = Document("d", sample_text)
    chunks = parse_strategy(spec).chunk(doc)
    covered = set()
    for c in chunks:
        assert doc.text[c.start : c.end] == c.text
        covered.update(range(c.start, c.end))
    heading_chars = {
        i for m in re.finditer(r"^#.*$", sample_text, re.M) for i in range(m.start(), m.end())
    }
    for m in re.finditer(r"\S+", sample_text):
        if spec.startswith("heading") and m.start() in heading_chars:
            # heading lines become chunk prefixes instead of chunk text
            assert m.start() not in covered
        else:
            assert m.start() in covered, m.group()


def test_fixed_windows_respect_size_and_overlap(sample_text):
    chunks = parse_strategy("fixed:size=5,overlap=2").chunk(Document("d", sample_text))
    assert all(len(c.text.split()) <= 5 for c in chunks)
    for a, b in zip(chunks, chunks[1:]):
        assert a.text.split()[-2:] == b.text.split()[:2]


def test_sentence_units_split_sentences_and_list_items(sample_text):
    units = [sample_text[s:e] for s, e in sentence_spans(sample_text)]
    assert units == [
        "# Backups",
        "We back up nightly.",
        "Retention is 30 days.",
        "## Restore",
        "- Stop the app.",
        "- Run restore.sh with the snapshot id.",
        "Then verify checksums!",
        "Done?",
    ]


def test_sentence_overlap_never_emits_a_subset_chunk(sample_text):
    chunks = parse_strategy("sentence:size=6,overlap=1").chunk(Document("d", sample_text))
    for a, b in zip(chunks, chunks[1:]):
        assert b.end > a.end


def test_heading_paths_and_prefixes(sample_text):
    assert [p for p, _ in heading_sections(sample_text)] == ["Backups", "Backups > Restore"]
    chunks = parse_strategy("heading:size=8").chunk(Document("d", sample_text))
    assert [c.prefix for c in chunks] == ["Backups", "Backups > Restore", "Backups > Restore", "Backups > Restore"]
    assert chunks[0].text == "We back up nightly. Retention is 30 days."
    assert chunks[0].indexed_text.startswith("Backups\n")
    assert all("#" not in c.text for c in chunks)


def test_heading_path_pops_to_sibling_level():
    text = "# A\n\nx\n\n## B\n\ny\n\n### C\n\nz\n\n## D\n\nw\n"
    assert [p for p, _ in heading_sections(text)] == ["A", "A > B", "A > B > C", "A > D"]


@pytest.mark.parametrize(
    "spec, message",
    [
        ("tiles:size=5", "unknown strategy"),
        ("fixed", "size must be"),
        ("fixed:size=5,overlap=5", "smaller than size"),
        ("heading:size=5,overlap=1", "bad parameter"),
        ("sentence:size=x", "must be an integer"),
    ],
)
def test_parse_strategy_errors(spec, message):
    with pytest.raises(ValueError, match=message):
        parse_strategy(spec)


def test_parse_strategy_label_is_canonical():
    assert parse_strategy("fixed:overlap=10,size=40").label == "fixed:size=40,overlap=10"
    assert parse_strategy("heading:size=50").label == "heading:size=50"


def test_tokenize_drops_stopwords_and_plural_s():
    assert tokenize("What are the Snapshots kept for? class") == ["snapshot", "kept", "class"]


def test_bm25_ranks_matching_chunk_first_and_ignores_zero_scores(sample_text):
    chunks = parse_strategy("heading:size=8").chunk(Document("d", sample_text))
    hits = BM25Index(chunks).search("restore snapshot id", 10)
    assert hits[0][0].text.startswith("- Run restore.sh")
    assert all(score > 0 for _, score in hits)
    assert len(hits) < len(chunks)


def test_locate_requires_a_unique_passage():
    doc = Document("d", "alpha beta alpha")
    assert locate(doc, "beta") == (6, 10)
    with pytest.raises(CorpusError, match="more than once"):
        locate(doc, "alpha")
    with pytest.raises(CorpusError, match="not found"):
        locate(doc, "gamma")


def test_load_questions_errors_name_file_and_line(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "a.md").write_text("Alpha beta gamma.\n")
    docs = load_docs(tmp_path / "docs")
    good = {"id": "q1", "question": "beta?", "doc": "a", "evidence": "beta"}
    cases = [
        ("not json", "invalid JSON"),
        (json.dumps({**good, "id": "q2", "evidence": ""}), "missing or empty field"),
        (json.dumps({**good, "id": "q2", "doc": "zzz"}), "unknown document"),
        (json.dumps({**good, "id": "q2", "evidence": "delta"}), "evidence not found"),
    ]
    for line, message in cases:
        path = tmp_path / "q.jsonl"
        path.write_text(json.dumps(good) + "\n" + line + "\n")
        with pytest.raises(CorpusError, match=rf"q.jsonl:2: {message}"):
            load_questions(path, docs)
    path.write_text(json.dumps(good) + "\n" + json.dumps(good) + "\n")
    with pytest.raises(CorpusError, match="duplicate question id"):
        load_questions(path, docs)


def test_sample_questions_load(data_dir):
    docs = load_docs(data_dir / "docs")
    questions = load_questions(data_dir / "questions.jsonl", docs)
    assert len(docs) == 4 and len(questions) == 18
    for q in questions:
        assert docs[q.doc_id].text[q.start : q.end] == q.evidence
