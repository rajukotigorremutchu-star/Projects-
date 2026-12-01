# driftwatch — feature drift monitor for model inputs (stdlib only)

## Problem
A model trained on last quarter's data keeps scoring after the world changes: an upstream system starts sending gross instead of net income, a new sales channel appears, a field quietly goes blank more often. Accuracy metrics arrive weeks later, once labels exist. Input drift can be checked the same day. `driftwatch` compares a batch of current model inputs with a baseline, column by column, and tells a scheduler whether it is safe to score.

## Architecture
```
baseline.csv ─┐                    per column:
              ├─► read_columns() ─► infer_kind() from baseline (numeric | categorical)
current.csv ──┘                     missing-rate change
                                    numeric:     PSI on baseline-quantile bins + two-sample KS (D, p-value)
                                    categorical: PSI over category union + share of unseen categories
                                    │
                              Thresholds ─► status: drift > missing_column > warn > ok
                                    │
                            build_report() ─► JSON report + text table ─► exit code
```
- `driftwatch/stats.py` – quantile binning, smoothed PSI, tie-aware KS statistic, asymptotic KS p-value.
- `driftwatch/monitor.py` – CSV loading, type inference, per-column rules, report assembly.
- `driftwatch/cli.py` – CLI; exit 0 no drift, 1 drift or missing column (or warnings with `--fail-on-warn`), 2 bad input or arguments.
- `data/make_sample.py` – seeded generator for `baseline.csv` / `current.csv` (400 loan applications each).
- `data/expected_report.json` – the report for the sample, checked by a test.

## Setup
```
pip install -r requirements.txt   # pytest only; runtime is the standard library (Python 3.11+)
```

## Usage
```
python -m driftwatch data/baseline.csv data/current.csv --ignore application_id --out report.json
```
Output on the sample:
```
column                kind         status               psi  reasons
channel               categorical  drift              1.918  PSI 1.918 >= drift threshold 0.25; 23.8% of current rows have unseen categories ['partner_api']
income                numeric      drift              0.418  PSI 0.418 >= drift threshold 0.25; KS test rejects same distribution (D=0.300, p=2.4e-16)
employment_type       categorical  warn               0.000  missing rate changed 1.5% -> 14.0%
age                   numeric      ok                 0.060  -
credit_score          numeric      ok                 0.033  -
loan_amount           numeric      ok                 0.022  -
region                categorical  ok                 0.002  -
summary: 2 drift, 0 missing, 1 warn, 4 ok
```
The sample plants three changes (income ×1.25, a new `partner_api` channel, employment type missing 15% of the time instead of 2%) and all three are flagged; the four unchanged columns pass. Options: `--bins`, `--psi-warn` (0.10), `--psi-drift` (0.25), `--ks-alpha` (0.01), `--ignore COL` (repeatable), `--fail-on-warn`.

Tests: `python -m pytest -q` (26 tests).

## Design decisions
- **PSI decides severity, KS only warns.** With thousands of rows KS rejects for shifts too small to matter; PSI is an effect size, so it sets `drift`. A significant KS result alone raises `warn`.
- **Bins come from baseline quantiles**, so each bin holds about the same baseline share and the outer bins are open-ended: current values outside the baseline range are still counted.
- **Smoothing instead of infinity.** Each share gets `1e-4` before the log, so an empty bin or a brand-new category gives a large finite PSI.
- **Ties handled explicitly.** The KS loop steps past equal values on both sides before comparing CDFs, so discrete features (age, scores) do not show false gaps.
- **Type comes from the baseline.** A non-numeric value showing up in a numeric column is reported as `drift`, because it would usually break the model's feature pipeline.
- **Missingness is its own check**, since PSI is computed on non-missing values and would not see a column going blank.

## Limitations
- **PSI is noisy on small batches.** Measured on two samples from the same normal distribution (200 trials, 10 bins): mean PSI 0.060 and 95th percentile 0.111 at 300 rows each; 0.017 / 0.032 at 1,000; 0.006 / 0.012 at 3,000. Below about 1,000 rows the 0.1 warn line will fire on noise. Rows under 30 non-missing values are not tested at all.
- **PSI of a new category depends on the smoothing constant.** The 1.918 for `channel` is driven by `1e-4`; read it as "very large", not as a calibrated number.
- The KS p-value is the asymptotic approximation with Stephens' correction, not an exact test, and it assumes continuous data; with many ties it is conservative.
- Univariate only: no checks on correlations between features, on label drift, or on model output drift.
- Whole files are loaded into memory; there is no streaming, sampling, or windowing over time.
- CSV with a header row and UTF-8 only. Numeric-looking ids must be excluded with `--ignore`, or they will drift every time.
