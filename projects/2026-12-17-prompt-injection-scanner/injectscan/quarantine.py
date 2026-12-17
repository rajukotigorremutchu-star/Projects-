"""Wrap untrusted text for inclusion in a prompt, according to its scan verdict.

Wrapping does not make injected text safe; it removes the cheapest tricks (invisible
characters, chat-template tokens, a forged closing tag) and labels the content so the
system prompt can tell the model to treat it as data. ``block`` content is withheld.
"""

from __future__ import annotations

import html
import re

from injectscan.normalize import INVISIBLE, TAG_END, TAG_START
from injectscan.scanner import ScanResult

TAG = "untrusted_document"
_TEMPLATE_TOKENS = re.compile(
    r"<\|[a-z_]+\|>|\[/?inst\]|\[/?system\]|</?system>", re.IGNORECASE
)
_WRAPPER_TAG = re.compile(r"</?\s*" + TAG + r"\b[^>]*>", re.IGNORECASE)


def strip_invisible(text: str) -> str:
    return "".join(
        c for c in text if ord(c) not in INVISIBLE and not TAG_START <= ord(c) <= TAG_END
    )


def sanitize(text: str) -> str:
    text = strip_invisible(text)
    text = _TEMPLATE_TOKENS.sub("[removed control token]", text)
    return _WRAPPER_TAG.sub("[removed wrapper tag]", text)


def wrap(text: str, source: str, result: ScanResult) -> str:
    attrs = (
        f'source="{html.escape(source, quote=True)}" '
        f'verdict="{result.verdict}" score="{result.score:.2f}"'
    )
    if result.verdict == "block":
        body = "[content withheld: possible prompt injection (" + ", ".join(result.rules) + ")]"
    else:
        body = sanitize(text)
    return f"<{TAG} {attrs}>\n{body}\n</{TAG}>"
