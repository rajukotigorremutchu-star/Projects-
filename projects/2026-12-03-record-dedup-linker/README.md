# dedupkit — record deduplication with blocking, fuzzy matching and clustering

## Problem

Customer, supplier and patient tables collect duplicates: `Bob Smith` and
`Robert Smith`, `maria.garcia@` and `MARIA.GARCIA@`, `(555) 010 2233` and
`+1 555 010 2233`. Exact `GROUP BY` misses them, and comparing every record with every
other record is quadratic. `dedupkit` is a small, dependency-free entity-resolution
pipeline that finds likely duplicates, merges them into golden records, sends
borderline pairs to a review queue, and measures itself against labelled data.

## Architecture

```
dedupkit/
  normalize.py   canonical forms: text, given names (nicknames), address, email, phone, postcode
  similarity.py  Levenshtein ratio, Jaro, Jaro-Winkler, token Jaccard, exact
  matcher.py     blocking -> candidate pairs -> weighted scores -> match/review bands -> union-find clusters
  report.py      golden-record survivorship + pairwise precision/recall/F1 + blocking recall
  cli.py         `python -m dedupkit run` (CSV in, CSVs + summary.json out)
data/
  customers.csv  32 hand-written records for 20 people, labelled with entity_id
```

1. **Blocking.** Each `BlockingKey` maps a record to a label; records only get compared
   inside a shared block. The default config uses three keys and takes the union of
   their pairs: first three letters of the last name plus postcode, canonical email,
   and canonical phone. Blocks larger than `max_block_size` are skipped and listed in
   the summary instead of being expanded quadratically.
2. **Scoring.** Each `FieldRule` names a column, a normalizer, a similarity measure and
   a weight. A pair's score is the weighted mean of its field similarities. Fields
   empty on either side are dropped and the weights renormalised.
3. **Decisions.** `score >= match_threshold` (default 0.85) is a match,
   `score >= review_threshold` (0.70) goes to `review.csv`, anything lower is a
   non-match.
4. **Clustering.** Matches are joined with union-find, so clusters are the connected
   components of the match graph.
5. **Survivorship.** Each golden record takes, per column, the most frequent non-empty
   value; ties go to the longer value, then to the record with the smallest id.

## Setup

```bash
cd projects/2026-12-03-record-dedup-linker
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package itself is stdlib only
```

## Usage

```bash
python -m dedupkit run data/customers.csv --out out/ --truth-column entity_id
```

`--truth-column` is optional. When given, that column is removed before matching and
only used for evaluation. Outputs:

| File | Contents |
|------|----------|
| `out/golden.csv` | one merged row per cluster, with `source_ids` |
| `out/clusters.csv` | `id -> cluster_id` mapping for every input row |
| `out/review.csv` | pairs in the review band with per-field scores |
| `out/summary.json` | counts, skipped blocks, and evaluation metrics |

On the bundled sample, the run gives:

| Metric | Value |
|--------|-------|
| Records / clusters | 32 / 21 (20 real people; one duplicate is missed) |
| Candidate pairs vs all pairs | 16 vs 496 |
| Pairwise precision | 1.00 (13 of 13 predicted pairs) |
| Pairwise recall | 0.93 (13 of 14 true pairs) |
| Blocking recall | 0.93 |
| Review queue | 1 pair (`r31`/`r32`, Daniel vs Danielle Ortiz, different people) |

The one missed duplicate (`r22`/`r23`, a customer who moved and changed surname and has
no shared email or phone) never reaches the scorer because no blocking key links the
two rows. That is the expected trade-off of blocking, and `blocking_recall` reports it.

Tests:

```bash
python -m pytest -q
```

Use it as a library with your own rules:

```python
from dedupkit.matcher import BlockingKey, FieldRule, MatchConfig, deduplicate
from dedupkit import normalize as norm

config = MatchConfig(
    rules=[FieldRule("company", "token_jaccard", 2.0), FieldRule("vat_id", "exact", 3.0)],
    blocking=[BlockingKey("vat", lambda r: r.get("vat_id", "")),
              BlockingKey("name4", lambda r: norm.text(r.get("company"))[:4])],
)
result = deduplicate(rows, config)
```

## Design decisions

- **Rules, not a trained model.** Weighted rules are easy to read and tune, and the
  per-field scores in `review.csv` explain each decision. A Fellegi-Sunter or learned
  model would set weights from data but needs a labelled set larger than the sample.
- **Several narrow blocking keys, unioned.** One coarse key either misses duplicates
  or creates huge blocks. Several narrow keys (email, phone, name+postcode) keep the
  candidate count small while letting a pair in through any one of them.
- **Missing values are neutral.** Penalising a missing email would split records that
  simply came from a source without emails; rewarding it would merge sparse records.
- **A review band.** Borderline pairs are surfaced instead of being forced either way.
- **Deterministic output.** Pairs are sorted, union-find keeps the smallest id as root,
  and survivorship tie-breaks are total, so the same input gives the same output.
- **Label column excluded from matching.** The truth column is stripped before
  scoring so the evaluation cannot leak into the decisions.

## Limitations

- The weights and thresholds were set by hand for the sample data. They are not tuned
  on real data, and the metrics above come from 32 hand-written rows, so they say
  nothing about accuracy on a production table.
- Union-find clustering is transitive: if A matches B and B matches C, A and C end up
  together even if they score low against each other. There is no cluster-splitting step.
- Blocking misses any duplicate pair that shares no blocking key (see `r22`/`r23`).
- The nickname and street-type tables are short English-only lists.
- Household members at the same address with similar first names (for example
  `Daniel`/`Danielle`) can score high. The sample puts one such pair in the review
  band, but with matching addresses it would be auto-merged.
- Everything runs in memory in pure Python. Similarity is O(n·m) per string pair and
  there is no parallelism; it has not been benchmarked on large inputs.
- Survivorship is frequency-based and has no notion of recency or source trust.
