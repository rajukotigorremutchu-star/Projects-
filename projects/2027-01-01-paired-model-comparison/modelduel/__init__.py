"""modelduel: decide whether a candidate classifier beats the current one on
the same labeled test rows, with paired statistics. Stdlib only.

Modules:
    data      CSV loading/validation: a 0/1 label and two score columns for
              the same rows; errors name file and line
    metrics   thresholded metrics (accuracy, precision, recall, F1), Brier
              score and tie-aware ROC AUC
    stats     McNemar's test (exact binomial and mid-p) on disagreements and
              DeLong's test for two correlated AUCs
    compare   paired bootstrap of metric differences, verdicts and the
              superiority / non-inferiority gate
    cli       python -m modelduel compare
"""

__version__ = "0.1.0"
