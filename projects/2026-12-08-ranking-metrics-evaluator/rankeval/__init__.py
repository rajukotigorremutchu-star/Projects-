"""rankeval: offline evaluation of ranked retrieval and recommendation results.

Standard library only. Pipeline:

    load qrels (graded judgments) + run (scored results) -> deterministic
    ranking per query -> per-query metrics (P@k, R@k, AP, RR, nDCG@k) ->
    mean scores, and paired significance tests when comparing two runs
"""

__version__ = "0.1.0"
