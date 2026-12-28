"""permimp: permutation feature importance with leakage checks, stdlib only.

Modules:
    data        CSV loading/validation for a numeric feature table with a
                0/1 label column
    model       deterministic L2 logistic regression (full-batch GD)
    metrics     ROC AUC (tie-aware), accuracy, log loss and their chance
                levels
    importance  repeated permutation importance for single features and
                correlated feature groups, with spread, share of the
                model's lift over chance, and verdicts
    cli         python -m permimp run
"""

__version__ = "0.1.0"
