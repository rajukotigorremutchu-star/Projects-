"""labelaudit: find likely mislabeled rows in a labeled text dataset.

Out-of-fold probabilities from a multinomial Naive Bayes model feed a
confident-learning audit: per-class confidence thresholds, a confident joint
of given vs. likely-true labels, estimated noise per class and a ranked list
of rows to review. Standard library only.
"""

__version__ = "0.1.0"
