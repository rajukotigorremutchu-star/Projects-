# permimp — permutation feature importance with leakage checks

## Problem

"Which features matter?" is usually answered with model coefficients or a
tree's split counts. Both describe the model's internals, not how much the
model's held-out score depends on each column, and both are easy to misread
when columns are correlated or when one column is leaking the label.

`permimp` fits a model on a training file and measures, on a held-out
file, how much the score drops when a column's values are shuffled across
rows. It repeats each shuffle (30 times by default) to show the spread,
shuffles correlated columns jointly as groups, reports each column's share
of the model's lift over chance, and flags a single column that carries so
much of that lift on its own that it looks like target leakage. A
`--fail-on-dominant` gate turns that into a CI check.

## Architecture

```
permimp/
  data.py        CSV loader: numeric features + a 0/1 label; --drop columns;
                 errors name file and line
  model.py       deterministic L2 logistic regression (full-batch GD on
                 standardized features)
  metrics.py     ROC AUC (average ranks for ties), accuracy, log loss, each
                 with a direction and a chance level
  importance.py  correlated groups (union-find over |Pearson r|), joint
                 permutation, repeated importances, verdicts and flags
  cli.py         python -m permimp run
data/
  generate.py    seeded subscription-churn export with a leak (scenario and
                 ground truth in its docstring)
  train.csv      3000 rows
  test.csv       1500 rows
```

Definitions, for a column set S on the evaluation file:

| Quantity | Definition |
|---|---|
| drop (one repeat) | baseline score − score with S shuffled (reversed for log loss, so positive always means S helped) |
| mean, p05, p95 | mean and 5th/95th percentiles of the drops over the repeats |
| chance | AUC 0.5; accuracy = majority-class rate; log loss of always predicting the prevalence |
| lift | how much better the baseline is than chance |
| share | mean drop / lift |
| verdict | `helps` if p05 > tolerance, `hurts` if p95 < −tolerance, otherwise `no effect` (tolerance 0.001 by default) |
| `dominant` | a single column with share ≥ `--max-share` (0.5 by default) |
| `masked` | a group that helps while none of its members helps alone |

Every permutation is seeded from `(seed, column-set name, repeat)`, so a
column's numbers do not change when other columns are added or dropped.

## Setup

```bash
cd projects/2026-12-28-permutation-importance
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python data/generate.py                     # optional: rewrites the sample CSVs
```

## Usage

```bash
python -m permimp run --train data/train.csv --test data/test.csv \
    --label churned --fail-on-dominant
```

Output on the sample data (exit code 1):

```
metric auc on 1500 rows, 30 repeats, seed 0
baseline 0.9910  chance 0.5000  lift 0.4910
correlated groups: tenure_months+total_charges

feature                               coef     mean      p05      p95  share  verdict
refund_issued                        2.729   0.2895   0.2737   0.3054    59%  helps [dominant]
tenure_months+total_charges                  0.0081   0.0056   0.0117     2%  helps
tenure_months                       -0.573   0.0059   0.0034   0.0080     1%  helps
support_calls                        0.612   0.0026   0.0009   0.0045     1%  no effect
monthly_charges                      0.384   0.0026   0.0010   0.0041     1%  no effect
month_to_month                       0.411   0.0012  -0.0005   0.0032     0%  no effect
total_charges                       -0.160   0.0005  -0.0003   0.0012     0%  no effect
survey_score                        -0.067   0.0002  -0.0001   0.0004     0%  no effect

possible leakage: refund_issued carries >= 50% of the lift on its own; check when it is recorded
```

An AUC of 0.99 on churn is the first warning. `refund_issued` is paid
mostly after a customer cancels, so in a historical export it is a near
copy of the label. Because the model leans on it, the real drivers look
like they barely matter. Dropping it (exit code 0):

```bash
python -m permimp run --train data/train.csv --test data/test.csv \
    --label churned --drop refund_issued --fail-on-dominant
```

```
baseline 0.8146  chance 0.5000  lift 0.3146
correlated groups: tenure_months+total_charges

feature                               coef     mean      p05      p95  share  verdict
tenure_months+total_charges                  0.1696   0.1572   0.1835    54%  helps
tenure_months                       -0.718   0.1367   0.1185   0.1530    43%  helps
support_calls                        0.570   0.0601   0.0518   0.0708    19%  helps
month_to_month                       0.547   0.0553   0.0468   0.0663    18%  helps
monthly_charges                      0.450   0.0319   0.0196   0.0421    10%  helps
total_charges                       -0.144   0.0081   0.0055   0.0103     3%  helps
survey_score                         0.006  -0.0002  -0.0003  -0.0000    -0%  no effect
```

The four columns in the generator's ground truth now help, the noise column
`survey_score` shows no effect, and the tenure/total_charges group is worth
more together (54%) than either column alone. The group row is not flagged
dominant on purpose: a correlated group carrying most of the signal is
often legitimate.

Other options: `--metric accuracy|log_loss`, `--repeats N`, `--seed N`,
`--group-threshold R` / `--no-auto-groups`, `--group a,b` (repeatable),
`--max-share F`, `--tolerance T`, `--json`.

Run the tests:

```bash
python -m pytest -q    # 22 passed
```

## Design decisions

- **Measure on held-out data.** Importance on the training file rewards
  columns the model memorized; the CLI always fits on `--train` and
  measures on `--test`.
- **Repeats and percentiles instead of one shuffle.** A single shuffle can
  land anywhere; the p05-p95 range shows whether a column's effect is
  distinguishable from shuffle noise.
- **Share of lift, not raw drop.** A 0.03 AUC drop means little on its own;
  relative to the model's 0.31 lift over chance it is about 10%, which is
  comparable across metrics and datasets.
- **Groups are permuted jointly.** Shuffling one of two correlated columns
  produces rows that never occur (a 2-month customer with 5,000 in total
  charges). Shuffling them together keeps rows realistic and answers "what
  is this information worth?" for the pair.
- **Seeds per column set.** Seeding from the set's name keeps results
  stable when the column list changes, which makes diffs between runs
  meaningful.
- **Dominance is a prompt to look, not a proof.** The default 50% threshold
  came from this sample, where the leak scored 59% and the strongest real
  feature 43%. It is a heuristic to tune on your own data.

## Limitations

- The spread reflects shuffle randomness only. It does not include sampling
  uncertainty of the test set or of model training; a bootstrap over test
  rows (not implemented) would be needed for that.
- Only the built-in logistic regression is wired into the CLI. The
  `audit()` function accepts any `predict(X) -> scores` callable, but there
  is no plug-in loader for other model types.
- Features must be numeric; categorical columns must be encoded first.
- Groups come from linear (Pearson) correlation on the evaluation file and
  can miss nonlinear dependence. Connected components can also chain weakly
  related columns into one group.
- The `masked` flag is covered by a unit test of its rule, but it did not
  trigger on the sample data. With a linear model, correlated copies rarely
  hide each other completely.
- A leak that is only partial (say, present for 30% of positives) may stay
  under the dominance threshold. Passing the gate does not prove there is
  no leakage.
- Pure Python: each repeat rescores the whole evaluation file. That is fine
  for thousands of rows and tens of columns (the sample run takes about
  2 seconds) but slow for large tables.
