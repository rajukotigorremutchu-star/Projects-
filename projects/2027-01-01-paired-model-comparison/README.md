# modelduel — paired comparison of two classifiers on the same test rows

## Problem

A retrained model scores 0.805 AUC on the holdout and the production model
scored 0.779. Is the new one better, or is that noise? The usual shortcut
(compare the two numbers, or check whether two separate confidence
intervals overlap) ignores that both models were scored on the *same*
rows. Their errors are strongly correlated, so the difference is much more
certain than either number alone, and overlapping intervals say little.

`modelduel` takes one CSV with a label and the scores of two models for
the same rows and answers the question with paired statistics:

- DeLong's test and a confidence interval for the AUC difference, using
  the covariance between the two AUC estimates;
- McNemar's test (exact binomial and mid-p) on the rows where exactly one
  of the two models is correct at a threshold;
- a paired bootstrap interval for accuracy, precision, recall, F1 and Brier
  score differences;
- a verdict on one primary metric and a CI gate: `--require superior`
  (the candidate must be better) or `--require noninferior --margin M`
  (it may be worse by at most M, for example a cheaper model).

## Architecture

```
modelduel/
  data.py     CSV loader: 0/1 label + two score columns; errors name file
              and line; a missing score is an error, never a dropped row
  metrics.py  thresholded metrics, Brier score, midranks, tie-aware AUC
  stats.py    McNemar (exact, mid-p) and DeLong (midrank components,
              Sun & Xu 2014) for two correlated AUCs
  compare.py  paired bootstrap, oriented improvements, verdict and gates
  cli.py      python -m modelduel compare
data/
  generate.py seeded churn scenario (described in its docstring)
  scores.csv  3000 rows: model_v1 (current), model_v2, model_lite
```

| Quantity | Definition |
|---|---|
| improvement | B − A, or A − B for Brier, so positive always means B is better |
| AUC interval | improvement ± z·se, se from DeLong's covariance of the two AUCs |
| other intervals | percentile interval of the improvement over paired bootstrap resamples (1000 by default, seeded) |
| verdict | `B better` if the primary interval's low end > 0, `B worse` if its high end < 0, otherwise `inconclusive` |
| non-inferior | primary interval's low end > −margin |

## Setup

```bash
cd projects/2027-01-01-paired-model-comparison
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python data/generate.py                     # optional: rewrites data/scores.csv
```

## Usage

Is the retrained model better than production?

```bash
python -m modelduel compare --data data/scores.csv --a model_v1 --b model_v2 --require superior
```

```
A = model_v1 (current), B = model_v2 (candidate)
3000 rows, 587 positive, threshold 0.5, 95% intervals

metric            A        B  B better by       low      high  method
auc          0.7785   0.8051      +0.0266   +0.0119   +0.0414  delong  <- primary
accuracy     0.8090   0.8173      +0.0083   -0.0037   +0.0200  bootstrap
precision    0.5180   0.5499      +0.0318   -0.0127   +0.0770  bootstrap
recall       0.3424   0.3663      +0.0239   -0.0120   +0.0596  bootstrap
f1           0.4123   0.4397      +0.0274   -0.0083   +0.0650  bootstrap
brier        0.1339   0.1260      +0.0079   +0.0040   +0.0123  bootstrap

McNemar at threshold 0.5: A right/B wrong 146, B right/A wrong 171, both right 2281, both wrong 402
  exact p 0.1776, mid-p 0.1608
DeLong AUC: diff +0.0266, se 0.0075, z 3.54, p 0.0004, correlation of the AUC estimates 0.72

verdict on auc: B better
gate superior: PASS (auc improvement lower bound +0.0119 > 0)
```

The ranking improvement is clear (p = 0.0004), and the probabilities are
better calibrated too (Brier interval above zero). At the 0.5 threshold,
though, the two models disagree on only 317 of 3000 rows and McNemar
cannot tell them apart. If the business decision is a cut-off at 0.5, the
accuracy gain is not established yet; it would need more data or a
different threshold.

Is the cheaper distilled model good enough to replace production?

```bash
python -m modelduel compare --data data/scores.csv --a model_v1 --b model_lite \
    --require noninferior --margin 0.02     # exit 0
python -m modelduel compare --data data/scores.csv --a model_v1 --b model_lite \
    --require noninferior --margin 0.01     # exit 1
```

```
DeLong AUC: diff -0.0069, se 0.0059, z -1.16, p 0.2461, correlation of the AUC estimates 0.84

verdict on auc: inconclusive; non-inferior at margin 0.01: no
gate noninferior: FAIL (auc improvement lower bound -0.0185 <= -margin -0.0100)
```

"No significant difference" is not the same as "no worse". The lite model
could be up to 0.0185 AUC worse, so it passes a 0.02 margin and fails a
0.01 one. The margin is a product decision and should be set before
looking at the result.

Other options: `--label COL`, `--threshold T`, `--primary
auc|accuracy|precision|recall|f1|brier`, `--confidence 0.9`, `--reps N`,
`--seed N`, `--json`. Exit codes: 0 gate passed or no gate, 1 gate failed,
2 bad input.

Run the tests:

```bash
python -m pytest -q    # 18 passed
```

## Design decisions

- **Paired everything.** Both tests and the bootstrap use the pairing:
  DeLong's covariance term, McNemar's discordant rows, and bootstrap
  resamples that draw the same rows for both models. On the sample, the
  two AUC estimates have a correlation of 0.72 to 0.84, which unpaired
  intervals would throw away.
- **One primary metric decides.** The table shows six metrics, but only
  the primary one drives the verdict and the gate. Passing if any of six
  intervals clears zero would raise the false-positive rate well above 5%.
- **Oriented improvements.** Every column reads "B better by", including
  Brier, where lower is better. That removes a common sign mistake.
- **Mid-p next to exact p.** The exact McNemar test is conservative with
  few discordant rows; mid-p is closer to the nominal level. Both are
  shown, and a note appears when the accuracy bootstrap and the mid-p
  disagree on significance.
- **DeLong via midranks.** The O(N log N) formulation gives the same
  variance as the O(m·n) definition (checked against a brute-force
  reference in the tests) and handles tied scores.
- **Errors instead of dropped rows.** A blank score for one model would
  silently shrink one side of the comparison; the loader stops with the
  line number instead.

## Limitations

- Two models at a time. Comparing several candidates against production
  needs a multiplicity correction (for example Holm) that is not
  implemented.
- The DeLong interval is a normal approximation. It can be too narrow
  with few positives or AUCs near 1; the tool only adds a note when a
  class has fewer than 30 rows.
- The bootstrap is a plain percentile bootstrap over rows. It assumes rows
  are independent; repeated rows per customer or time-correlated rows need
  a block or cluster bootstrap, which is not provided.
- The threshold is fixed and shared by both models. If each model would
  get its own tuned threshold, tune them on a separate split first; tuning
  on the test rows biases the comparison.
- The false-positive rate of DeLong's test was checked only in one
  simulation setting (300 null datasets of 200 rows, rejection rate
  between 1.5% and 9%); it is not a general guarantee.
- Pure Python. The sample run (3000 rows, 1000 resamples) takes about one
  second; the bootstrap cost grows with rows × resamples.
