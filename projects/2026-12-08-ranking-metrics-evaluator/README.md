# rankeval — offline ranking evaluation with paired significance tests

## Problem

Search, retrieval-augmented generation and recommender teams compare ranking models
offline before running an online test: "does the new reranker beat the lexical
baseline?" The answer depends on details that are easy to get silently wrong: how
ties in scores are ordered, whether a query the system skipped counts as zero or
disappears from the average, how graded judgments feed nDCG, and whether a higher
mean over a dozen queries is anything more than noise. `rankeval` is a small,
dependency-free evaluator that states each of those conventions, applies them the
same way every time, and reports a paired confidence interval and p-value when
comparing two runs.

## Architecture

```
rankeval/
  io.py       qrels / run readers; line-numbered errors; deterministic ranking
  metrics.py  P@k, Recall@k, AP, RR, nDCG@k; per-query and mean scores
  compare.py  paired diffs -> win/tie/loss, bootstrap CI, randomization test
  cli.py      `python -m rankeval eval` and `python -m rankeval compare`
data/
  qrels.tsv       12 queries, graded 0-3 judgments
  run_bm25.tsv    lexical baseline scores (simulated)
  run_rerank.tsv  reranker scores (simulated); q12 missing on purpose
```

Flow: **parse qrels + run → rank each query (score desc, doc id asc) → per-query
metrics → means → (compare) per-query differences → CI and p-value**.

File formats are whitespace-separated, one record per line, `#` comments allowed:

| File | Columns |
|------|---------|
| qrels | `query_id doc_id relevance` (integer grade ≥ 0) |
| run | `query_id doc_id score` (float; higher ranks first) |

## Setup

```bash
cd projects/2026-12-08-ranking-metrics-evaluator
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package itself is stdlib only
python -m pytest -q               # 30 passed
```

Requires Python 3.10+.

## Usage

Score one run:

```bash
python -m rankeval eval --qrels data/qrels.tsv --run data/run_rerank.tsv --k 5 10
```

```
queries evaluated: 11
map        0.7807
mrr        0.8485
p@5        0.7273
recall@5   0.7384
ndcg@5     0.8323
p@10       0.4455
recall@10  0.8779
ndcg@10    0.8478
skipped (no relevant docs): q10
missing from run (scored 0): q12
```

Add `--per-query` for one row per query, `--json` for machine-readable output, and
`--rel-threshold 2` to count only grades ≥ 2 as relevant for the binary metrics.

Compare a candidate (B) against a baseline (A):

```bash
python -m rankeval compare --qrels data/qrels.tsv \
  --run-a data/run_bm25.tsv --run-b data/run_rerank.tsv --metric ndcg@10
```

```
metric: ndcg@10   queries: 11
run A mean: 0.7670
run B mean: 0.8478
B - A:      +0.0808  (95% bootstrap CI -0.1497 .. +0.2276)
p-value:    0.5430 (two-sided paired randomization, exact)
per query:  B better 10, tied 0, A better 1
```

The sample data is built to show why the missing-query rule matters: the reranker
wins on 10 of 11 queries, but it returned nothing for q12, which scores 0 and
widens the interval enough that the difference is not significant. With q12 removed
from the qrels, the same comparison gives +0.1852 (CI +0.1272 .. +0.2428,
p = 0.0020). On MAP the reranker is slightly *worse* (−0.0302, p = 0.835), which is
why the metric is an explicit argument rather than a hidden default.

Exit codes: `0` success, `2` unreadable or malformed input, or an unknown metric.

## Design decisions

- **Deterministic ranking.** Runs are re-sorted by score, ties broken by doc id, so
  line order in the file never changes a result. Duplicate docs keep their highest
  score instead of being counted twice. NaN scores are rejected.
- **Missing queries score zero; empty queries are skipped.** A judged query absent
  from the run counts as a failure, so a system cannot raise its mean by abstaining.
  A query with no relevant documents is excluded (all metrics would be 0/0) and is
  listed in the output rather than dropped silently. Queries that appear only in the
  run are ignored and listed.
- **Stated metric conventions.** nDCG uses exponential gain `2^g − 1` and an ideal
  ranking built from all judged documents, including ones the system never
  retrieved. P@k divides by k even if fewer results were returned. Unjudged
  documents are non-relevant.
- **Paired statistics.** Both runs are scored on the same queries, so the tests
  work on per-query differences. The randomization test enumerates all 2^n sign
  patterns when n ≤ 16 (exact p-value) and samples with add-one smoothing above
  that. The bootstrap uses percentile intervals. All randomness comes from a seeded
  `random.Random`, so a compare run is reproducible.
- **Standard library only**, so it runs in CI or a notebook without installs.

## Limitations

- The sample runs are simulated from the judgments with Gaussian noise; the numbers
  above illustrate the tool, not the quality of any real BM25 or reranker model.
- Twelve queries is far too few for real decisions; the wide intervals on the
  sample data are the honest result, not a bug.
- Percentile bootstrap intervals are known to under-cover with small samples; BCa
  intervals are not implemented.
- No multiple-comparison correction: comparing many runs or metrics and picking the
  smallest p-value will overstate significance.
- Only one relevance threshold per run, and no per-topic weighting, judged-only
  ("condensed") evaluation, or unjudged-document handling beyond "non-relevant",
  which can penalise a new system that retrieves documents the pool never judged.
- Pure Python: the exact test is fine up to 16 queries and the sampled test up to a
  few thousand, but very large evaluations would want a vectorised implementation.
- Results were checked against hand-computed values in the tests, not against
  `trec_eval`; small convention differences (for example linear vs exponential
  nDCG gain) mean numbers will not always match other tools.
