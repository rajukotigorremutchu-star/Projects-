# conformkit — split conformal prediction intervals and sets with per-group coverage diagnostics

## Problem

A model's point prediction or top class says nothing about how wrong it might be.
Split conformal prediction wraps any already-trained model and turns its outputs into
an interval (regression) or a set of labels (classification) that contains the true
value with probability at least `1 - alpha`, using only a held-out calibration split
and the assumption that calibration and future rows are exchangeable. The guarantee is
*marginal*, though: it can hold overall while a hard sub-population is badly
under-covered. `conformkit` builds the intervals and sets and reports coverage per
group so that gap is visible. Standard library only.

## Architecture

```
conformkit/
  conformal.py    finite-sample conformal quantile; regressors (absolute and
                  sigma-normalized residual); classifiers (LAC, APS, randomized APS)
  diagnostics.py  coverage, mean width / set size, size histogram, per-group report
                  with a binomial band that flags under- and over-coverage
  cli.py          `regress` and `classify` commands: calibrate on one CSV split,
                  evaluate on another, print a table or JSON
data/
  make_data.py        seeded generator for the sample data
  regression.csv      1,000 rows: x, pred, sigma, y, segment (calm/noisy), split
  classification.csv  1,200 rows: p_a, p_b, p_c, label, group (easy/hard), split
```

Every predictor has `fit(...)` on calibration rows and `predict(...)` on new rows.

- **Quantile.** `qhat` is the `ceil((n + 1)(1 - alpha))`-th smallest calibration score.
  If that rank exceeds `n` the result is infinite, so too little calibration data gives
  unbounded intervals or the full label set instead of quietly under-covering.
- **Absolute residual.** Score `|y - pred|`, interval `pred ± qhat`. Same width everywhere.
- **Normalized residual.** Score `|y - pred| / sigma`, interval `pred ± qhat * sigma`,
  where `sigma` is any per-row difficulty estimate you already have.
- **LAC.** Score `1 - p(true label)`; the set is every label with `1 - p <= qhat`.
  Smallest sets on average, can be empty.
- **APS.** Score is the probability mass of all labels ranked at or above the true one;
  the set is the top labels until that mass reaches `qhat`. Never empty, conservative.
- **Randomized APS.** Score `mass above y + u * p(y)` with `u ~ U(0, 1)` drawn from a
  seeded RNG. Removes most of APS's slack; sets can be empty.
- **Group report.** For each group: n, coverage, mean width or set size, and a status of
  `under` / `over` / `ok` against a normal-approximation band around `1 - alpha`, or
  `few_rows` when the group has fewer than 20 rows.

## Setup

```bash
cd projects/2026-12-12-conformal-prediction
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt   # only pytest; the package is stdlib only
python -m pytest -q               # 37 passed
```

## Usage

```bash
python -m conformkit regress  data/regression.csv     --alpha 0.1 --group-col segment
python -m conformkit classify data/classification.csv --alpha 0.1 --group-col group
python -m conformkit classify data/classification.csv --methods lac --json
```

Options: `--split-col` (default `split`), `--calib-split` (`calib`), `--eval-split`
(`test`), `--group-col`, `--methods`, `--json`; for `regress` also `--y-col`,
`--pred-col`, `--sigma-col`; for `classify` `--label-col` and `--prob-prefix` (`p_`,
so columns `p_a`, `p_b`, ... define the classes).

Output on the bundled data (500 / 600 calibration rows, evaluated on the other half):

```
alpha=0.1  calibration rows=500
absolute        coverage=0.8920 (target 0.9)  mean_width=4.7996  qhat=2.3998
  calm           n=264  coverage=1.0000  mean_size=4.7996   over
  noisy          n=236  coverage=0.7712  mean_size=4.7996   under
normalized      coverage=0.8820 (target 0.9)  mean_width=4.0048  qhat=1.577164
  calm           n=264  coverage=0.9205  mean_size=2.4867   ok
  noisy          n=236  coverage=0.8390  mean_size=5.7031   under

alpha=0.1  calibration rows=600
aps             coverage=1.0000 (target 0.9)  mean_set_size=2.7817  qhat=0.999864
  easy           n=419  coverage=1.0000  mean_size=2.6874   over
  hard           n=181  coverage=1.0000  mean_size=3.0      over
aps-randomized  coverage=0.9400 (target 0.9)  mean_set_size=1.6167  qhat=0.948707
  easy           n=419  coverage=0.9427  mean_size=1.4081   over
  hard           n=181  coverage=0.9337  mean_size=2.0994   ok
lac             coverage=0.9033 (target 0.9)  mean_set_size=1.3867  qhat=0.812033
  easy           n=419  coverage=0.9284  mean_size=1.2601   ok
  hard           n=181  coverage=0.8453  mean_size=1.6796   under
```

What this shows on this synthetic sample (not a claim about real models):

- Fixed-width intervals hit roughly 90% overall but only 77% in the noisy segment and
  100% in the calm one. Scaling by the (deliberately imperfect) `sigma` narrows that gap
  and shrinks average width; it does not close it, because `sigma` is a poor match to
  the real noise.
- With an over-confident classifier, plain APS needs nearly all three labels to reach
  90%, randomized APS reaches 94% with sets about 40% smaller, and LAC gives the
  smallest sets but under-covers the hard group.
- Overall coverage a little under 0.9 (0.882, 0.892) is within the sampling noise
  expected for 500 test rows; the guarantee is about the average over calibration draws.

## Design decisions

- **Wrap, don't train.** Inputs are model outputs in a CSV, so this works with any model
  and keeps the code small. The cost is that methods needing model internals or refits
  (CQR, jackknife+, cross-conformal) are out of scope.
- **Infinite quantile instead of an error.** Too few calibration rows is a valid state
  with a well-defined answer (predict everything); the CLI warns and reports `qhat=inf`.
- **Group report as the main output.** Marginal coverage alone is what the method
  guarantees and is therefore the least informative number; per-group coverage is
  where problems show.
- **Seeded randomization.** Randomized APS takes a seed so runs and tests are repeatable.
  One `u` is drawn per row and shared by all of that row's labels, so sets stay nested.
- **Deterministic ties.** Labels with equal probability are ordered by name.

## Limitations

- Only split conformal: half the labelled data is spent on calibration, and results vary
  with which rows land in the calibration split. No cross-conformal or jackknife+.
- Coverage is marginal. The group report detects under-coverage but nothing here fixes
  it; Mondrian (per-group) calibration is not implemented.
- The exchangeability assumption is not checked. Under distribution shift, such as a
  time-ordered split with drift, the guarantee does not hold.
- The `under` / `over` flags use a normal approximation that is loose for small groups and
  does not correct for testing many groups.
- No RAPS regularisation, no conformalized quantile regression, no multi-label support.
- Pure Python, whole CSV in memory; intended for thousands to low millions of rows. No
  benchmarks were run. The bundled data is synthetic.
