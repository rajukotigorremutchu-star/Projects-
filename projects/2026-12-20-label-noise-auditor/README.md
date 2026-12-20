# labelaudit — find likely mislabeled rows with confident learning

## Problem

Hand-labeled datasets (support tickets, intents, moderation decisions) always
contain some wrong labels. They cap how good a model trained on them can get,
and they quietly corrupt evaluation sets. Reading every row to find them does
not scale; sorting by "model disagrees with label" flags every hard example
and every row from a class the model is weak on.

`labelaudit` produces a short, ranked review list instead. It trains a simple
text model with k-fold cross-validation so every row is scored by a model that
never saw it, then applies **confident learning** (Northcutt, Jiang and Chuang,
2021): per-class confidence thresholds, a confident joint of given vs. likely
true labels, an estimate of how many labels are wrong in each class, and the
rows most likely to be among them, each with a suggested label.

## Architecture

```
labelaudit/
  model.py      tokenizer (stop words, word bigrams)
                NaiveBayes          multinomial NB, Lidstone smoothing, log-sum-exp
                stratified_folds    seeded, class-balanced fold assignment
                out_of_fold_proba   one model per fold, held-out probabilities
  confident.py  per_class_thresholds  t_j = mean p_j over rows labeled j
                confident_joint       C[given][likely true], unsure rows skipped
                calibrate             rescale C rows to label counts -> joint Q
                audit                 noise rate per class, estimated issue count,
                                      issues ranked by self-confidence
  cli.py        python -m labelaudit audit  (text report, JSON, review CSV,
                truth-column detection metrics, --fail-above CI gate)
data/
  generate.py   seeded generator
  tickets.csv   600 support tickets in 4 imbalanced classes; 47 labels flipped
                (8% target), with the real category kept in true_label
```

Flow: CSV → out-of-fold probabilities (n × classes) → thresholds →
confident joint → calibrated joint → estimated issue count → ranked issues.

## Setup

```bash
cd projects/2026-12-20-label-noise-auditor
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 16 passed
```

## Usage

```bash
python -m labelaudit audit data/tickets.csv --id-col ticket_id --truth-col true_label --top 3
```

```
rows: 600   estimated label issues: 61 (10.2%)

confident joint (rows = given label):
given\likely         account       billing      shipping     technical   noise
account                  160             8             6             2    9.1%
billing                    6           137             3             2    7.4%
shipping                   4             4           145             5    8.2%
technical                  8             6             6            86   18.9%

top 3 rows to review (lowest self-confidence first):
   T0532  shipping -> billing  p(given)=0.000  p(suggested)=1.000  Hi team, please refund the duplicate charge why did the p...
   ...

against truth column: 47 real issues, 60 flagged, precision 0.78, recall 1.00, suggested label correct 1.00
```

Other options:

| Option | Meaning |
|---|---|
| `--text-col`, `--label-col`, `--id-col` | column names (defaults `text`, `label`, row number) |
| `--truth-col` | known true labels; adds precision/recall of the flagged rows |
| `--folds`, `--seed` | cross-validation folds (5) and fold shuffling seed (0) |
| `--alpha`, `--no-bigrams` | Naive Bayes smoothing and features |
| `--json PATH` | full report: thresholds, confident joint, noise rates, issues |
| `--issues-csv PATH` | flagged rows as a review sheet |
| `--fail-above F` | exit 1 when the estimated noise rate exceeds F (for CI on a labeling pipeline) |

Exit codes: 0 ok, 1 gate failed, 2 bad input (missing file or column, empty label).

## Design decisions

- **Out-of-fold probabilities, not in-sample.** A model scored on its own
  training rows partly memorises wrong labels; `test_out_of_fold_row_is_not_memorised`
  pins this down.
- **Per-class thresholds instead of one cut-off.** A row only counts as
  "likely class j" when p_j reaches the model's *average* confidence on rows
  labeled j, so a class the model finds hard is not flagged wholesale. Rows
  that pass no threshold stay out of the joint rather than being guessed.
- **Calibrated count, then ranking.** The confident joint is rescaled to the
  observed label counts to estimate how many issues exist; the review list is
  the off-diagonal rows ranked by self-confidence and capped at that estimate.
  This is close to the "confident joint off-diagonal" method of the paper, not
  its "prune by noise rate" variant.
- **Naive Bayes as the scorer.** It is fast, deterministic, stdlib-only and
  produces probabilities for text out of the box. The audit only consumes an
  `n × classes` probability matrix, so `confident.audit` works unchanged with
  probabilities from any other model.
- **Truth column for measurement.** The sample data keeps the real label next
  to the noisy one so detection quality is measured, not asserted.

## Limitations

- The detection numbers above are for this synthetic, template-based sample
  (one seed, 600 rows). Real ticket text is far messier; expect lower
  precision and recall, and measure with a hand-checked subset.
- Naive Bayes is overconfident (probabilities near 0 or 1), which makes
  self-confidence a coarse ranking signal: many flagged rows tie at 0.000.
  A better-calibrated model would rank more usefully.
- Every false positive in the sample comes from rows built to be ambiguous (a
  second sentence from another category). Confident learning cannot tell
  "wrong label" from "row that legitimately belongs to two classes"; a human
  still decides.
- Single-label, flat classes only; no multi-label or hierarchical labels.
- The model sees text only. Label errors that depend on metadata (customer
  tier, channel) are invisible to it.
- Everything is held in memory; fine for tens of thousands of rows, not
  millions.
