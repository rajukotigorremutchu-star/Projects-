# chunkbench — compare RAG chunking strategies by what retrieval returns

## Problem

Chunk size and chunking method are usually picked once ("512 tokens, 10%
overlap") and never checked. A bad choice fails quietly: the right passage
is cut across two chunks, so retrieval returns half an answer, or chunks are
so large that most of the context budget is spent on unrelated text.

`chunkbench` takes a folder of Markdown documents and a file of labeled
questions, where each question quotes the exact passage that answers it. It
chunks the corpus with each strategy you list, retrieves the top-k chunks
per question with BM25, and reports how often the whole passage came back
in one chunk, how much of it came back at all, how many words that cost,
and how many passages the chunker split so that no retrieval could return
them intact. `--min-hit` and `--max-context` turn the report into a CI gate.

## Architecture

```
chunkbench/
  corpus.py    load *.md documents and JSONL questions; each evidence passage
               must occur exactly once in its document (errors name file:line)
  chunkers.py  fixed word windows, sentence packing, heading-aware packing;
               every chunk keeps character offsets into its document
  retrieve.py  BM25 (k1=1.5, b=0.75) with lowercase tokens, a small stopword
               list and plural-s stripping
  evaluate.py  per-question metrics against evidence spans, per-strategy
               aggregates, ranking
  cli.py       python -m chunkbench run
data/
  docs/             four short ops-handbook documents (backups, deploys,
                    on-call, access), written for this sample
  questions.jsonl   18 questions with exact evidence passages
```

Strategies (sizes are in whitespace-separated words):

| Spec | Behaviour |
|---|---|
| `fixed:size=N,overlap=M` | windows of N words, each starting N−M words after the previous one |
| `sentence:size=N[,overlap=S]` | pack whole sentences, list items and heading lines up to N words; repeat the last S sentences in the next chunk when they fit |
| `heading:size=N` | split at Markdown headings, pack a section's paragraphs up to N words (oversized paragraphs fall back to sentences), and index each chunk with its heading path, e.g. `Backups and restore > Retention` |

A unit longer than N words is cut into N-word windows, so no chunk exceeds
the size except by the heading prefix.

Metrics, per question, over the top-k retrieved chunks:

| Metric | Definition |
|---|---|
| hit@k | a retrieved chunk contains the whole evidence span |
| coverage | share of evidence characters covered by the retrieved chunks together |
| MRR | 1 / rank of the first retrieved chunk that overlaps the evidence |
| context | words handed to the model: retrieved chunk text plus heading prefixes |
| split | no chunk in the whole chunking contains the evidence, so hit@k is impossible for that question |

Strategies are ranked by hit@k, then coverage, then less context.

## Setup

```bash
cd projects/2026-12-29-rag-chunking-benchmark
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
```

## Usage

```bash
python -m chunkbench run --docs data/docs --questions data/questions.jsonl
```

Output on the sample corpus (default strategies, k=3, exit code 0):

```
18 questions over 4 documents, top 3 chunks per question

strategy                     chunks avg words  hit@k coverage    MRR context  split
heading:size=60                  24      41.1   100%     100%   0.91   124.4     0%
sentence:size=60,overlap=0       21      44.7   100%     100%   0.94   138.6     0%
fixed:size=60,overlap=20         24      55.8   100%     100%   1.00   170.8     0%
fixed:size=60,overlap=0          18      52.2    67%     100%   1.00   165.0    33%

misses heading:size=60: none
misses sentence:size=60,overlap=0: none
misses fixed:size=60,overlap=20: none
misses fixed:size=60,overlap=0: q05, q07, q09, q11, q14, q18
```

What it shows on this sample: plain fixed windows cut 6 of 18 evidence
passages across a boundary. Coverage is still 100% because both halves were
retrieved, but the model gets the answer in two pieces. Overlap fixes the
splits at the cost of about 37% more context than heading-aware chunks;
sentence and heading packing reach the same hit rate without overlap
because they never cut inside a sentence.

With k=1 the ordering changes (`-k 1`):

```
strategy                     chunks avg words  hit@k coverage    MRR context  split
sentence:size=60,overlap=0       21      44.7    89%      89%   0.89    44.7     0%
fixed:size=60,overlap=20         24      55.8    83%      87%   1.00    56.3     0%
heading:size=60                  24      41.1    83%      83%   0.83    45.5     0%
fixed:size=60,overlap=0          18      52.2    67%      86%   1.00    59.6    33%
```

Heading-aware chunks lose here on q01, q06 and q12. Splitting at headings
turns each document's short intro paragraph into a chunk of its own, and
those small chunks win on generic words: "nightly backup" (q01) matches the
backups intro, "production" (q06) matches the access-management intro, and
"sev-2" (q12) matches the postmortem section instead of the severity list.
With 18 questions one question is 5.6 points, so these differences are
small and should be read as examples, not a verdict on the methods.

Compare your own strategies and gate on one in CI:

```bash
python -m chunkbench run --docs data/docs --questions data/questions.jsonl \
    --strategy heading:size=60 --min-hit 0.9 --max-context 150     # exit 0
python -m chunkbench run --docs data/docs --questions data/questions.jsonl \
    --min-hit 0.9                                                  # exit 1
# GATE FAILED fixed:size=60,overlap=0: hit rate 67% < 90%
```

Other options: `-k N`, `--json`. Exit codes: 0 ok, 1 a gate failed, 2 bad
input (unknown strategy, missing documents, evidence not found or not
unique, malformed JSON).

Run the tests:

```bash
python -m pytest -q    # 29 passed
```

## Design decisions

- **Evidence as an exact quote, mapped to a character span.** Labeling a
  question with a chunk id ties the labels to one chunking. A quoted passage
  is independent of chunking, so every strategy is scored against the same
  ground truth. Requiring it to be unique avoids silently matching the
  wrong occurrence.
- **hit@k and coverage are separate.** Coverage alone hides the split
  problem (the fixed-window row above has 100% coverage and a 67% hit rate).
  hit@k alone hides partial answers. Showing both, plus the split rate,
  separates "the chunker cut it" from "retrieval missed it".
- **Context words next to quality.** Overlap and bigger chunks almost
  always raise hit rates; the useful question is what they cost. The
  `--max-context` gate makes that cost a requirement.
- **BM25, not embeddings.** It is deterministic, dependency-free and fast,
  so results are reproducible in CI. The chunk/evidence bookkeeping does not
  depend on the retriever: `evaluate_question()` takes any ranked chunk
  list.
- **Heading text is a prefix, not part of the span.** It is indexed (and
  counted in context words) because a real pipeline would send it to the
  model, but it is not document text that answers anything, so it does not
  count as evidence coverage.

## Limitations

- Sizes are whitespace words, not model tokens. Real token counts are
  usually higher and vary by tokenizer.
- Only BM25 is wired into the CLI. Embedding retrieval often ranks
  differently, and heading prefixes or overlap can help or hurt it in other
  ways than shown here.
- The sample is tiny (4 documents, 18 questions) and written by the same
  author as the questions, so the questions share many words with their
  passages. Real user questions are usually phrased differently, which
  lowers BM25 hit rates for every strategy.
- Sentence splitting is a regex on `.`, `!` and `?` followed by whitespace;
  abbreviations such as "e.g." or "v1.2 " cause extra splits. Markdown
  tables and code blocks get no special handling.
- An evidence passage that is longer than the chunk size is always counted
  as split; pick a size above your longest answer passage or read the split
  column with that in mind.
- No statistical test is run between strategies. With small question sets
  a difference of one or two questions is noise.
