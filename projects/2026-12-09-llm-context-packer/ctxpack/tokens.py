"""Token estimation.

Real tokenizers differ between model families, so ctxpack does not ship one. The
default estimator splits text into word runs and single punctuation marks and
charges one token per started block of four characters for word runs and one token
per punctuation mark. It is an approximation; any callable ``str -> int`` (for
example a wrapper around a real tokenizer) can be passed to the packer instead.
"""

from __future__ import annotations

import math
import re
from typing import Callable

TokenCounter = Callable[[str], int]

_PIECE = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def estimate_tokens(text: str) -> int:
    """Return an approximate token count for ``text``."""
    total = 0
    for match in _PIECE.finditer(text):
        piece = match.group()
        if piece[0].isalnum() or piece[0] == "_":
            total += max(1, math.ceil(len(piece) / 4))
        else:
            total += 1
    return total


def word_count(text: str) -> int:
    """Whitespace-separated word count; a crude counter useful in tests."""
    return len(text.split())
