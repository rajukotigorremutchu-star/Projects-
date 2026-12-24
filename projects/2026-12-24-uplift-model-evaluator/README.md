# upliftkit — uplift modeling and Qini evaluation for randomized campaigns

## Problem

A churn or response model answers "who will convert?". A campaign team
needs a different answer: "whose behaviour does the campaign *change*?".
Some customers buy anyway (targeting them wastes a discount), some never
buy, and some are put off by being contacted. In the sample data, emailing
everyone in the test log produces fewer orders than emailing nobody
(17.2% vs 18.8%), yet some segments respond strongly.

`upliftkit` fits uplift models on a randomized experiment log (who was
treated, who converted, plus features), scores a held-out log, and shows
whether the predicted uplift ranks customers usefully: Qini and uplift
curves, a normalized Qini coefficient, decile tables of observed vs.
predicted uplift, and the incremental conversions from targeting only the
top 10/20/30/50%. A `--min-qini` gate turns that into a CI check.

## Architecture

```
upliftkit/
  data.py     CSV loader: 0/1 treatment and outcome, numeric features,
              both arms present; errors name the line. Arm summary and ATE.
  models.py   deterministic L2 logistic regression (full-batch GD on
              standardized features, optional sample weights) and three
              uplift meta-models:
                t_learner        p(y|x, treated model) - p(y|x, control model)
                s_learner        one model on [x, t, t*x]; p(x,1) - p(x,0)
                class_transform  model z = [t == y]; uplift = 2 p(z|x) - 1,
                                 arms reweighted to 50/50 when the split was not
  metrics.py  Qini curve, uplift curve, Qini coefficient, normalized Qini,
              AUUC, decile table, policy gain at a targeting fraction
  cli.py      python -m upliftkit evaluate
data/
  generate.py seeded discount-email experiment (scenario and ground truth in
              its docstring); 40% treated
  train.csv   4000 rows
  test.csv    2000 rows
```

Definitions, for the top k units ranked by predicted uplift (Nt/Nc treated
and control counts, Yt/Yc their conversions):

| Metric | Formula |
|---|---|
| Qini curve | `Q(k) = Yt − Yc · Nt / Nc` (0 while Nc = 0) |
| Uplift curve | `U(k) = (Yt/Nt − Yc/Nc) · k` (0 while an arm is empty) |
| Qini coefficient | area under Q (x = fraction targeted) minus the area under the straight line to Q(N) |
| Normalized Qini | Qini coefficient / the oracle ranking's (treated converters first, control converters last); 1 = oracle, 0 = random |
| Policy gain at f | `U(f·N)`, the estimated incremental conversions from treating the top fraction f |

Curves are evaluated after each group of tied scores, so a constant score
gets exactly the random line regardless of row order.

## Setup

```bash
cd projects/2026-12-24-uplift-model-evaluator
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 29 passed
python data/generate.py                     # optional: rewrites data/*.csv identically
```

## Usage

```bash
python -m upliftkit evaluate --train data/train.csv --test data/test.csv --min-qini 0.1
```

```
test log: 2000 rows, 783 treated / 1217 control, conversion  17.2% vs  18.8%, average effect -1.58 pts

model                qini  norm qini     auuc   incremental conv. at top 10/20/30/50%
t_learner           11.87      0.174    14.92   10.3 / 32.6 / 28.3 / 26.8
s_learner           12.37      0.181    16.19   12.9 / 22.3 / 43.7 / 31.8
class_transform     13.62      0.199    19.12   23.4 / 37.8 / 52.8 / 31.3

treating everyone: -31.5 incremental conversions (test log scale)

deciles for class_transform (bin 1 = highest predicted uplift):
 bin     n  treat  ctrl   rate T   rate C  observed  predicted
   1   200     92   108    22.8%    11.1%    +11.7p     +12.1p
   2   200     64   136    17.2%    11.0%     +6.2p      +6.6p
   3   200     79   121    21.5%    14.0%     +7.5p      +3.1p
   ...
  10   200     78   122    16.7%    29.5%    -12.8p     -16.1p

OK: best normalized Qini 0.199 >= 0.1
```

Read it as: emailing everyone loses about 31 orders on this log, while
emailing only the top 30% by predicted uplift gains about 53. Other options:
`--models t_learner,class_transform`, `--bins 5`, `--epochs 500`,
`--json report.json` (full curves summary, policy table and bins),
`--treatment-col/--outcome-col/--id-col` for other column names. Exit codes:
0 ok, 1 below `--min-qini`, 2 bad input.

## Design decisions

- **Evaluate on groups, never on individuals.** No unit is observed both
  treated and untreated, so every metric compares the arms within a ranked
  prefix. That is why the tool needs a randomized log and a held-out set.
- **Three simple meta-learners over one base model.** Swapping how uplift is
  framed (two models, one model with interactions, a transformed target)
  while keeping the same logistic regression makes their differences visible
  instead of hiding them behind model capacity.
- **Reweight the class transformation.** `2·p(z) − 1` equals uplift only at a
  50/50 split; the sample is 40/60, so each arm's rows are weighted to half
  of the total.
- **Tie groups in curves.** Sorting ties by row order would let a constant
  score look better or worse than random depending on the file's order.
- **Normalize against the oracle.** Raw Qini areas scale with log size and
  base rate; dividing by the oracle's area gives a number that can be gated
  in CI across datasets.
- **Deterministic full-batch training** so the gate never flakes.

## Limitations

- Only valid for randomized treatment assignment. Observational data needs
  propensity adjustment, which is not implemented and not checked.
- Linear base model. The sample's "sleeping dogs" segment (long tenure and
  recent order) is an interaction the models only partly capture; the
  deciles show it as noise in bins 4 to 9.
- No confidence intervals. With 2000 test rows the gap between the three
  models (0.174 to 0.199 normalized Qini) is small and may not be
  significant; do not pick a model from one split.
- Binary treatment and binary outcome only; no revenue outcomes, multiple
  treatments or costs per contact.
- Pure-Python gradient descent: fine for tens of thousands of rows, slow
  beyond that (the sample run takes about 3 seconds).
- The sample data is synthetic, generated from the formula in
  `data/generate.py`; the numbers above say nothing about real campaigns.
