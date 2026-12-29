"""Load Markdown documents and labeled questions, and locate each question's evidence.

A question file is JSON Lines; each line is an object with

    id        unique question id
    question  the query text sent to retrieval
    doc       document id (Markdown file name without ``.md``)
    evidence  an exact passage of that document that answers the question

The evidence must occur exactly once in its document so that it maps to one
character span. Errors name the file and line.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class CorpusError(ValueError):
    """Raised for unreadable or inconsistent documents and question files."""


@dataclass(frozen=True)
class Document:
    doc_id: str
    text: str


@dataclass(frozen=True)
class Question:
    qid: str
    question: str
    doc_id: str
    evidence: str
    start: int  # character offset of the evidence in the document
    end: int  # exclusive


REQUIRED_FIELDS = ("id", "question", "doc", "evidence")


def load_docs(directory: str | Path) -> dict[str, Document]:
    """Read every ``*.md`` file in ``directory`` (sorted by name)."""
    directory = Path(directory)
    if not directory.is_dir():
        raise CorpusError(f"{directory}: not a directory")
    docs: dict[str, Document] = {}
    for path in sorted(directory.glob("*.md")):
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        if not text.strip():
            raise CorpusError(f"{path}: document is empty")
        docs[path.stem] = Document(path.stem, text)
    if not docs:
        raise CorpusError(f"{directory}: no .md documents found")
    return docs


def locate(doc: Document, evidence: str) -> tuple[int, int]:
    """Return the (start, end) span of ``evidence`` in ``doc``.

    Raises CorpusError when the passage is missing or occurs more than once.
    """
    first = doc.text.find(evidence)
    if first < 0:
        raise CorpusError(f"evidence not found in document {doc.doc_id!r}")
    if doc.text.find(evidence, first + 1) >= 0:
        raise CorpusError(
            f"evidence occurs more than once in document {doc.doc_id!r}; quote a longer passage"
        )
    return first, first + len(evidence)


def load_questions(path: str | Path, docs: dict[str, Document]) -> list[Question]:
    path = Path(path)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise CorpusError(f"{path}: {exc.strerror or exc}") from exc
    questions: list[Question] = []
    seen: set[str] = set()
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        where = f"{path}:{lineno}"
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CorpusError(f"{where}: invalid JSON ({exc.msg})") from exc
        if not isinstance(row, dict):
            raise CorpusError(f"{where}: expected a JSON object")
        missing = [f for f in REQUIRED_FIELDS if not isinstance(row.get(f), str) or not row[f].strip()]
        if missing:
            raise CorpusError(f"{where}: missing or empty field(s): {', '.join(missing)}")
        qid = row["id"]
        if qid in seen:
            raise CorpusError(f"{where}: duplicate question id {qid!r}")
        seen.add(qid)
        doc = docs.get(row["doc"])
        if doc is None:
            raise CorpusError(f"{where}: unknown document {row['doc']!r}")
        try:
            start, end = locate(doc, row["evidence"])
        except CorpusError as exc:
            raise CorpusError(f"{where}: {exc}") from None
        questions.append(Question(qid, row["question"], doc.doc_id, row["evidence"], start, end))
    if not questions:
        raise CorpusError(f"{path}: no questions found")
    return questions
