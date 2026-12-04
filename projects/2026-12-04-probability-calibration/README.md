# calibkit — probability calibration diagnostics and post-hoc calibrators

## Problem

A classifier that says "0.9" should be right about 90% of the time. Many models are
not: boosted trees and neural networks are often over-confident, and class weighting
or resampling shifts probabilities away from real rates. That matters whenever the
probability itself is used, for example to set a risk threshold, rank leads by
expected value, or show a confidence to a user. `calibkit` measures how far a model's
scores are from observed rates and fits small post-hoc calibrators on a held-out split,
using only the Python standard library.

## Architecture

```
calibkit/
  metrics.py      Brier score, log loss, accuracy, reliability bins (uniform or quantile),
                  ECE (expected calibration error), MCE (max calibration error)
  calibrators.py  Identity baseline, Platt scaling, isotonic regression, histogram binning
  cli.py          `compare` (fit on one split, rank on another) and `diagram` (text plot)
data/
  make_scores.py  seeded generator for the sample data
  scores.csv      1,200 rows of id, score, label, split (600 calib / 600 test)
```

- **Reliability bins.** Predictions are grouped by score, either into equal-width bins on
  [0, 1] or equal-count bins. For each bin the mean score (confidence) is compared with
  the fraction of positives (observed rate). The signed gap is positive when the model
  is over-confident in that bin.
- **ECE / MCE.** ECE is the count-weighted mean absolute gap across bins; MCE is the
  largest gap.
- **Platt scaling.** Fits `p = sigmoid(a * logit(score) + b)` by Newton-Raphson on log
  loss, with Platt's smoothed targets so the fit stays finite on separable data.
  `a < 1` means the original scores were too extreme.
- **Isotonic regression.** Pool-adjacent-violators gives a non-decreasing step function;
  predictions interpolate between block centres.
- **Histogram binning.** Each score is replaced by the Laplace-smoothed positive rate of
  its fixed-width bin.

All calibrators share `fit(scores, labels)` / `predict(scores)`.

## Setup

```bash
cd projects/2026-12-04-probability-calibration
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q
```

## Usage

```bash
python -m calibkit compare data/scores.csv --out out/
python -m calibkit diagram data/scores.csv --method uncalibrated
python -m calibkit diagram data/scores.csv --method isotonic --bins 5
```

Options: `--score-col`, `--label-col`, `--split-col`, `--fit-split` (default `calib`),
`--eval-split` / `--split` (default `test`), `--bins`, `--methods`.

Output of `compare` on the bundled sample (fit on the 600 calib rows, scored on the
600 test rows):

```
method        ece      ece_quantile  mce      brier    log_loss  accuracy
-------------------------------------------------------------------------
histogram     0.04987  0.04987       0.08605  0.18567  0.55242   0.73
platt         0.05152  0.05854       0.1592   0.18529  0.54802   0.73167
isotonic      0.05156  0.04473       0.11781  0.18343  0.54035   0.73167
uncalibrated  0.1224   0.11903       0.25181  0.20257  0.59723   0.69
```

The sample data is synthetic: it was generated so that the true positive rate is
`sigmoid(0.5 * logit(score) - 0.3)`, i.e. the scores are too extreme and slightly too
high. On this data all three calibrators roughly halve ECE and lower Brier score and
log loss. These numbers describe this one synthetic sample, not real models.

`diagram` prints one row per bin, with `#` for the observed rate and `|` for the mean
confidence:

```
        bin     n   conf    obs     gap
[0.50,0.60)    42  0.550  0.310  +0.240  ############          |
```

## Design decisions

- **Separate fit and evaluation splits.** Calibrators are always scored on data they did
  not see; fitting isotonic regression and scoring it on the same rows would look
  near-perfect and mean nothing.
- **Two ECE variants.** Equal-width ECE is the common definition but is noisy when bins
  are sparse; equal-count ECE is reported next to it so you can see when they disagree.
- **Platt in logit space.** Taking `logit(score)` as the input means `a = 1, b = 0` is
  the identity, so the fitted parameters are directly readable as "how over-confident"
  and "how biased".
- **Stdlib only.** The algorithms are short enough to implement directly, which keeps the
  package easy to read and install. The cost is speed (pure Python loops).
- **Accuracy is reported but not optimised.** Calibration changes which side of 0.5 some
  predictions fall on, so accuracy at 0.5 can move. Ranking metrics such as AUC are
  unchanged by Platt scaling and only slightly changed by the step-function methods.

## Limitations

- Binary classification only; no multi-class or temperature scaling.
- ECE depends on the number and type of bins and is a biased estimator on small
  samples. There are no confidence intervals or bootstrap estimates.
- Isotonic regression and histogram binning can overfit when the calibration split is
  small (a few hundred rows or fewer); nothing here warns about that.
- The CLI reads a whole CSV into memory and the code is pure Python, so it is meant for
  thousands to low millions of rows, not large-scale batch scoring. No benchmarks were
  run.
- The bundled data is synthetic; results on real models will differ.
