# citecheck — check that RAG answers are supported by the sources they cite

## Problem

A retrieval-augmented assistant answers with citations like `[kb-12]`, but a citation
is only a promise. The cited passage may not say what the sentence claims, the number
may have drifted (5 retries became 10), a "not" may have been dropped, the id may not
exist at all, or the sentence may carry no citation. Reading every answer by hand does
not scale, and calling a second model to judge each one is slow, costly and hard to
reproduce. `citecheck` is a fast, deterministic first-pass gate: it checks each
sentence of an answer against the passages it cites, gives every sentence a verdict
with a reason, and exits non-zero so it can run in CI over a regression set of
question/answer pairs. Standard library only.

## Architecture

```
citecheck/
  text.py     split_sentences(), extract_citations(), parse_answer(),
              content_tokens() (stopwords removed, small stemmer), numbers(), has_negation()
  support.py  windows() of 1..N source sentences, score_window(), best_evidence(),
              rank_sources(): the lexical support score plus number/negation checks
  checker.py  Policy, SentenceResult, Report, check_answer(): verdict rules
  cli.py      `check` command: JSON case file -> text or JSON report, exit 0/1/2
data/
  webhook_faq.json  3 synthetic KB passages, one grounded answer, one answer with
                    six planted problems (one of each kind)
```

Flow: `answer -> sentences (+ citations) -> best window in each cited source -> verdict -> report`

**Support score.** Each source is split into sentences and every window of one or two
consecutive sentences is scored against the claim:

```
score = 0.7 * (share of the claim's distinct content tokens found in the window)
      + 0.3 * (share of the claim's content-token bigrams found in the window)
```

The best window over the cited sources is the evidence. Two consistency checks run on
that window: every number in the claim must appear in it (after normalizing `1,000`
to `1000` and `2.50` to `2.5`), and negation must be present on both sides or neither.

**Verdicts**, decided in this order:

| Verdict | When | Fails the answer? |
|---|---|---|
| `skipped` | fewer than 3 distinct content words ("Here is how it works.") | no, not counted |
| `uncited` | no citation marker; a hint names the best source if it would be `supported` | yes, unless `--allow-uncited` |
| `invalid_citation` | every cited id is unknown | yes |
| `unsupported` | best cited score below `--weak` (0.35) | yes |
| `number_mismatch` | claim has a number the evidence window lacks | yes |
| `negation_mismatch` | negation on only one side | yes |
| `supported` | score at least `--supported` (0.6) | no |
| `weak` | between the two thresholds | no, a warning |

When an uncited source scores at least 0.2 higher than the best cited one and would
be `supported`, the result carries a "wrong citation?" hint naming it.
`groundedness = (supported + 0.5 * weak) / checked`.

## Setup

```bash
cd projects/2026-12-13-rag-citation-checker
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q               # 32 passed
```

## Usage

```bash
python -m citecheck check data/webhook_faq.json
```

```
grounded: PASS  groundedness 1.00 (5 supported, 0 weak, 5 checked)
  [skip] #0 Here is how it works.
  [ok  ] #1 Failed deliveries are retried up to 5 times with exponential backoff.
         supported: score 0.95 from kb-12; cited kb-12
  ...

hallucinated: FAIL  groundedness 0.00 (0 supported, 0 weak, 6 checked)
  [FAIL] #0 Failed deliveries are retried up to 10 times with exponential backoff.
         number_mismatch: number(s) not in source: 10; cited kb-12
  [FAIL] #1 Responses with a 4xx status code are retried, because the receiver ...
         negation_mismatch: negation appears in only one of claim and source; cited kb-19
  [FAIL] #2 Receivers should verify the signature with their endpoint secret.
         unsupported: best cited score 0.00 < 0.35; cited kb-12
         hint: better supported by kb-23 (score 1.00); wrong citation?
  [FAIL] #3 Deliveries are encrypted with AES-256 before they leave the service.
         unsupported: best cited score 0.12 < 0.35; cited kb-23
  [FAIL] #4 Signing secrets rotate automatically every 90 days.
         invalid_citation: unknown source id(s): kb-31; cited kb-31
  [cite] #5 Events that still fail go to the dead-letter queue.
         uncited: no citation; cited -
```

The command exits 1 because one answer failed. Other options: `--answer NAME`
(repeatable), `--format json`, `--supported`, `--weak`, `--min-tokens`, `--window`,
`--allow-uncited`. Exit code 2 means bad input (unreadable JSON, duplicate source id,
unknown answer name, inconsistent thresholds).

From Python:

```python
from citecheck.checker import Policy, check_answer

report = check_answer(answer_text, {"kb-12": "...", "kb-19": "..."}, Policy(supported_threshold=0.7))
report.passed, report.groundedness, [r.verdict for r in report.results]
```

## Design decisions

- **Lexical, not semantic.** Token overlap is deterministic, fast and explainable: a
  reviewer can see which window was used and why. The intent is a cheap gate in front
  of slower checks (human review or a model-based judge), not a replacement for them.
- **Recall of the claim, not of the source.** A one-line claim taken from a long
  passage should score high; the score asks "is what the sentence says in the
  source?", not "does the sentence cover the source?".
- **Bigrams for word order.** Unigrams alone give full credit to a claim that reuses
  the source's words in a different relation; 30% of the score comes from adjacent
  pairs.
- **Two-sentence windows.** Answers often merge two adjacent source sentences into
  one; scoring windows avoids penalizing that while keeping the evidence snippet short.
- **Numbers and negation as hard checks.** These are the hallucinations a high overlap
  score hides best ("5 times" vs "10 times", "are retried" vs "are not retried"), so
  they fail the sentence even when the words match.
- **Uncited is its own verdict.** A missing citation is a different defect from a wrong
  one; the hint shows when a source would have supported the sentence.

## Limitations

- Paraphrases with different words ("doubles" vs "increases twofold") score low, and
  a sentence that copies the source's words but changes their meaning in other ways
  than numbers or negation can still score high. No synonym list, embeddings or
  entailment model is used.
- The thresholds (0.6 and 0.35) and weights (0.7/0.3) were picked by hand on the
  bundled sample. They have not been tuned or measured on a labeled dataset, so there
  are no precision or recall figures for this tool.
- Negation detection is a word list. "Only 5xx responses trigger a retry" implies 4xx
  responses do not, but has no negation word, so a negation can be flagged or missed
  depending on phrasing. A negation elsewhere in a two-sentence window also counts.
- Number matching is exact after normalization: "30 seconds" vs "half a minute", or
  units and rounding ("5.0" vs "5" works, "5k" vs "5000" does not), are not reconciled.
  Numbers glued to letters, such as the 256 in `AES-256`, are ignored.
- Sentence splitting is rule based and English only. Lists, tables, code blocks and
  markdown bullets in answers are treated as plain text.
- Citation markers must be square-bracket ids (`[S1]`, `[S1, S2]`); footnote styles
  like `^1` or `(Source 1)` are not parsed.
- Each sentence is checked on its own: a claim that is only supported by combining
  two different sources, or by context from the previous sentence (pronouns like
  "it"), will score lower than it should.
