# ctxpack — fit prompts, chat history and retrieved documents into an LLM token budget

## Problem

A retrieval-augmented chat request has more candidate context than the model's window
can hold: a system prompt, the conversation so far, the user's new question, and a
ranked list of retrieved documents (often with near-duplicates). Something has to
decide what goes in, what gets cut, and what is left out, while keeping room for the
answer. Doing that with ad-hoc slicing tends to cut the newest question, leave holes
in the conversation, or spend half the budget on two copies of the same article.
`ctxpack` makes that decision explicitly and records a reason for every item, using
only the Python standard library.

## Architecture

```
ctxpack/
  tokens.py   estimate_tokens(): approximate counter; any str -> int callable can replace it
  shaping.py  truncate_to_tokens() (sentence, then word boundary), shingles() + jaccard()
  packer.py   Item, Decision, PackResult, pack(): the selection rules
  request.py  JSON request (system, messages, documents) -> list[Item]
  cli.py      `pack` command with text, JSON and chat-message output
data/
  support_request.json  synthetic support chat (5 turns) with 6 retrieved documents,
                        one of them a near-copy of the best one
```

Flow: `request.json -> items -> pack(budget, reserve) -> decisions -> to_messages()`

Selection rules in `pack()`:

1. The usable limit is `budget - reserve_output`. Every kept item costs its token
   count plus a fixed `overhead` (role markers, separators).
2. Pinned items (the system prompt and the latest user message) are always kept. If
   they alone exceed the limit, `BudgetError` is raised rather than silently cutting
   the question.
3. Other items are visited by priority, highest first; ties go to the newer item.
   Document priority is its retrieval score; older chat messages share one
   configurable priority (`--history-priority`, default 0.5).
4. With `dedup_threshold` set, a document whose 3-word-shingle Jaccard similarity to
   an already kept, higher-ranked document reaches the threshold is dropped.
5. An item that fits is kept. A truncatable item (documents by default) that does not
   fit is cut to the remaining space at a sentence boundary, falling back to a word
   boundary, and marked ` [truncated]`, as long as at least `min_truncated_tokens`
   of text survive. Otherwise it is dropped.
6. Chat history is kept contiguous: once a message is dropped, older messages are
   dropped too, so the model never sees a conversation with a hole in it.

`PackResult.to_messages()` renders the kept items in prompt order: one system message
(system prompt plus a `Context:` block with documents, best first, each prefixed with
its id for citation), then the kept chat messages oldest first.

## Setup

```bash
cd projects/2026-12-09-llm-context-packer
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q               # 27 passed
```

## Usage

CLI:

```bash
python -m ctxpack pack data/support_request.json --budget 400 --reserve 80 --dedup 0.8
```

```
budget 400, reserved for output 80, limit 320, used 305 (15 spare)

status     id           kind      priority tokens  reason
included   system       system      pinned     56  pinned
included   msg-4        message     pinned     36  pinned
included   kb-104       document      0.91    153  fits
dropped    kb-104-copy  document      0.88      0  near-duplicate of kb-104 (jaccard 0.85)
truncated  kb-087       document      0.74     60  cut from 134 to 56 tokens
dropped    kb-033       document      0.62      0  needs 129 tokens, 15 left
dropped    msg-3        message       0.50      0  needs 41 tokens, 15 left
...
kept 4 of 12 items
```

Raising `--history-priority 0.8` trades the second document for the previous
assistant turn. `--format json` prints decisions plus the rendered messages;
`--format messages` prints only the chat messages, ready for an API call. Exit codes:
0 success, 1 pinned items do not fit, 2 invalid input.

Library:

```python
from ctxpack.packer import Item, pack

items = [
    Item("system", "system", "Answer from the context only.", pinned=True),
    Item("q", "message", "How do I restart the workers?", pinned=True, position=3, role="user"),
    Item("kb-104", "document", doc_text, priority=0.91, truncatable=True),
]
result = pack(items, budget=4000, reserve_output=800, dedup_threshold=0.8,
              counter=my_tokenizer_count)   # e.g. a wrapper around the model's tokenizer
messages = result.to_messages()
for d in result.dropped:
    log.info("left out %s: %s", d.item.id, d.reason)
```

## Design decisions

- **Greedy by priority, not an optimal knapsack.** Greedy selection is predictable and
  easy to explain in a log line ("needs 129 tokens, 15 left"). It lets a lower-ranked
  short item fill leftover space, but it can miss a combination that would use the
  budget better.
- **Pinned items fail loudly.** Silently cutting the system prompt or the question
  produces confident wrong answers; an error makes the caller pick a bigger budget or
  shorten the prompt.
- **Pluggable token counter.** Tokenizers are model-specific, so the default is a
  documented heuristic and the real count is one argument away. Tests use a word
  counter so expected numbers are easy to check by hand.
- **Contiguous history as a post-pass.** Simpler than coupling it into the greedy loop;
  the cost is that tokens freed by the post-pass are not re-offered to other items.
- **Every item gets a decision and a reason.** Packing errors are a common, quiet cause
  of bad RAG answers; the report makes them visible.

## Limitations

- `estimate_tokens` is a heuristic and has not been measured against any real
  tokenizer; counts can be off in either direction, especially for code, numbers and
  non-English text. Pass a real counter and keep `--reserve` generous if exact limits
  matter.
- The per-item `overhead` is a single constant; real chat formats charge different
  amounts per role and for the documents block.
- Near-duplicate detection uses word shingles on the full text, so it catches copies
  and light edits, not paraphrases. It compares against the original text even when
  the kept document was truncated.
- Truncation keeps the start of a document. If the relevant passage is at the end,
  it is lost; chunking documents before retrieval avoids that.
- All older chat messages share one priority; there is no summarisation of dropped
  history.
- Tokens freed by the contiguous-history rule are left spare rather than reused.
