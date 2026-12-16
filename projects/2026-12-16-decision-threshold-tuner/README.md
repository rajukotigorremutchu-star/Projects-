# threshtune — cost-aware decision threshold selection with bootstrap stability and per-group checks

## Problem

A binary classifier outputs a score; the business needs a yes/no decision. The default
cut-off of 0.5 is almost never right: false positives and false negatives cost different
amounts, scores are often not calibrated probabilities, and teams usually have a hard
constraint such as "precision must stay above 60%" or "flag at most 2% of good
transactions". `threshtune` sweeps every distinct threshold on a validation set, picks one
for a stated objective, shows how much that choice moves under resampling, checks it per
sub-population and applies it to a held-out split. Standard library only.

## Architecture

```
threshtune/
  curve.py      sweep(): confusion counts at every distinct score (plus +inf) in
                O(n log n); precision, recall, FPR, F-beta per point
  select.py     objectives: min expected cost (CostMatrix), best F-beta, max recall at
                a precision floor, max recall under an FPR cap; make_selector()
  stability.py  seeded bootstrap of any selector, per-group report, holdout evaluate
  cli.py        `python -m threshtune VALIDATION.csv ...`, text or JSON output
data/
  make_data.py    seeded generator for the sample data
  validation.csv  1,500 rows: score, label, channel (online / in_store), 125 positives
  test.csv        1,500 rows from the same generator, 119 positives
```

- **Sweep.** A row is predicted positive when `score >= threshold`. Rows are sorted once
  and counts are accumulated; tied scores move together, so each point is a confusion
  matrix the data can actually produce. `+inf` (flag nothing) is always a candidate.
- **Cost.** `CostMatrix(fp, fn, tp=0, tn=0)` totals the cost of each point and picks the
  minimum. It also reports the Bayes cut-off `(fp - tn) / ((fn - tp) + (fp - tn))`,
  which is the right threshold *only if* scores are calibrated probabilities; comparing
  it with the empirical choice is a quick calibration smell test.
- **Constraints.** `precision` maximises recall among thresholds that flag at least one
  row and meet `--min-precision`; `fpr` maximises recall with FPR at most `--max-fpr`.
  When nothing qualifies the selector returns `None` and the CLI exits 1.
- **Ties.** Equal objective values resolve to the higher threshold (fewer positives), so
  results are deterministic and lean conservative.
- **Bootstrap.** Resample rows with replacement (seeded), re-run the same selector, report
  a percentile interval for the threshold and objective value and count infeasible
  resamples.

## Setup

```bash
cd projects/2026-12-16-decision-threshold-tuner
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q               # 29 passed
```

## Usage

```bash
python -m threshtune data/validation.csv --fn-cost 10 --bootstrap 200 \
    --group-col channel --eval data/test.csv
python -m threshtune data/validation.csv --objective fbeta --beta 2 --eval data/test.csv
python -m threshtune data/validation.csv --objective precision --min-precision 0.6
python -m threshtune data/validation.csv --objective fpr --max-fpr 0.02 --json
```

Options: `--objective` (`cost`, `fbeta`, `precision`, `fpr`), `--fp-cost`, `--fn-cost`,
`--beta`, `--min-precision`, `--max-fpr`, `--score-col` (`score`), `--label-col`
(`label`), `--group-col`, `--eval`, `--bootstrap N`, `--confidence` (0.9), `--seed`,
`--json`. Exit codes: 0 selected, 1 constraint infeasible, 2 bad input.

Output on the bundled data with a missed fraud costing 10x a false alarm:

```
rows=1500  positives=125  objective=cost
threshold=0.3719  value=386.0  precision=0.2766  recall=0.9360  fpr=0.2225  tp=117 fp=306 tn=1069 fn=8
bayes cut-off if scores were calibrated: 0.0909
bootstrap n=200  threshold interval=[0.3719, 0.4553]  median=0.4100  infeasible=0
  in_store     tp=63   fp=191  precision=0.2480  recall=0.9844  fpr=0.2271
  online       tp=54   fp=115  precision=0.3195  recall=0.8852  fpr=0.2154
eval: precision=0.2367  recall=0.8571  fpr=0.2382  tp=102 fp=329 tn=1052 fn=17
```

What this shows on this synthetic data: the empirical cost-optimal threshold (0.37) is far
from the Bayes cut-off (0.09) because the generator squashes scores, so they are not
calibrated; online fraud gets noticeably lower recall than in-store at the same threshold;
and recall on the test split (0.86) is lower than on validation (0.94), the usual optimism
of choosing and scoring on the same rows. Other objectives on the same data:

| Objective | Threshold | Val precision / recall | Test precision / recall |
|---|---|---|---|
| `fbeta --beta 2` | 0.4498 | 0.389 / 0.816 | 0.348 / 0.731 |
| `fpr --max-fpr 0.02` | 0.6054 | 0.683 / 0.448 | 0.731 / 0.412 |

## Design decisions

- **Distinct observed scores as candidates**, not a fixed grid: no resolution loss and no
  thresholds that produce an identical confusion matrix.
- **Selectors are plain callables over the sweep**, so the bootstrap, CLI and any new
  objective share one code path.
- **Precision is 1.0 when nothing is flagged**, but the precision objective requires at
  least one flagged row so "flag nothing" can never satisfy a precision floor.
- **Report the Bayes cut-off alongside, never instead of,** the empirical choice; the tool
  does not assume calibration.
- **Standard library only** to keep it dependency-free and easy to drop into a pipeline.

## Limitations

- One global threshold. Per-group thresholds are reported against, not optimised; choosing
  different thresholds per group has fairness and policy implications this tool does not
  handle.
- The bootstrap interval reflects resampling noise in the validation set only. It does not
  account for drift between validation and production, and with a step-shaped objective the
  interval can be lopsided (the sample run's lower bound equals the point estimate).
- Costs are constants per outcome; per-row costs (e.g. transaction amount) are not supported.
- The bundled data is synthetic and small; the numbers above describe that data, not any
  real model.
- The whole CSV is loaded into memory and the sweep is O(n log n) per run, so a 1,000-sample
  bootstrap on millions of rows is slow.
