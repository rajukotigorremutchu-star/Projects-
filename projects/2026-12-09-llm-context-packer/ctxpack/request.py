"""Load a chat request (system prompt, messages, retrieved documents) into packer items."""

from __future__ import annotations

import json
from pathlib import Path

from .packer import Item


class RequestError(ValueError):
    """Raised for malformed request files."""


def items_from_request(data: dict, history_priority: float = 0.5) -> list[Item]:
    """Convert a request dict into items.

    - ``system`` (string, optional) becomes a pinned system item.
    - ``messages`` (list of ``{role, content}``) become message items with priority
      ``history_priority``; the last message is pinned because it is the question
      being answered.
    - ``documents`` (list of ``{id, text, score}``) become truncatable document items
      whose priority is their retrieval score.
    """
    if not isinstance(data, dict):
        raise RequestError("request must be a JSON object")
    items: list[Item] = []
    system = data.get("system")
    if system:
        items.append(Item("system", "system", str(system), pinned=True))

    messages = data.get("messages") or []
    if not isinstance(messages, list):
        raise RequestError("'messages' must be a list")
    for i, msg in enumerate(messages):
        if not isinstance(msg, dict) or "content" not in msg:
            raise RequestError(f"message {i} needs a 'content' field")
        items.append(
            Item(
                f"msg-{i}",
                "message",
                str(msg["content"]),
                priority=history_priority,
                pinned=i == len(messages) - 1,
                position=i,
                role=str(msg.get("role", "user")),
            )
        )

    documents = data.get("documents") or []
    if not isinstance(documents, list):
        raise RequestError("'documents' must be a list")
    for i, doc in enumerate(documents):
        if not isinstance(doc, dict) or "text" not in doc:
            raise RequestError(f"document {i} needs a 'text' field")
        try:
            score = float(doc.get("score", 0.0))
        except (TypeError, ValueError) as exc:
            raise RequestError(f"document {i}: score must be a number") from exc
        items.append(
            Item(
                str(doc.get("id", f"doc-{i}")),
                "document",
                str(doc["text"]),
                priority=score,
                truncatable=bool(doc.get("truncatable", True)),
            )
        )
    return items


def load_request(path: str | Path, history_priority: float = 0.5) -> list[Item]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RequestError(f"{path}: invalid JSON ({exc})") from exc
    return items_from_request(data, history_priority)
