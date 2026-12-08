import math

import pytest

from rankeval.metrics import (
    average_precision,
    evaluate_query,
    evaluate_run,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)

RANKING = ["a", "b", "c", "d"]
JUDGMENTS = {"a": 2, "c": 1, "e": 3}  # e is relevant but never retrieved
RELEVANT = {"a", "c", "e"}


def test_precision_divides_by_k_even_for_short_lists():
    assert precision_at_k(["a"], RELEVANT, 5) == pytest.approx(1 / 5)
    assert precision_at_k(RANKING, RELEVANT, 3) == pytest.approx(2 / 3)


def test_recall_uses_all_relevant_docs_including_unretrieved():
    assert recall_at_k(RANKING, RELEVANT, 4) == pytest.approx(2 / 3)
    assert recall_at_k(RANKING, set(), 4) == 0.0


def test_average_precision_hand_computed():
    # hits at rank 1 (1/1) and rank 3 (2/3), divided by 3 relevant docs
    assert average_precision(RANKING, RELEVANT) == pytest.approx((1 + 2 / 3) / 3)


def test_reciprocal_rank():
    assert reciprocal_rank(["x", "y", "c"], RELEVANT) == pytest.approx(1 / 3)
    assert reciprocal_rank(["x", "y"], RELEVANT) == 0.0


def test_ndcg_hand_computed_with_exponential_gain():
    dcg = (2**2 - 1) / math.log2(2) + (2**1 - 1) / math.log2(4)
    ideal = (2**3 - 1) / math.log2(2) + (2**2 - 1) / math.log2(3) + (2**1 - 1) / math.log2(4)
    assert ndcg_at_k(RANKING, JUDGMENTS, 3) == pytest.approx(dcg / ideal)


def test_ndcg_is_one_for_ideal_ranking_and_zero_without_gain():
    assert ndcg_at_k(["e", "a", "c"], JUDGMENTS, 3) == pytest.approx(1.0)
    assert ndcg_at_k(["a"], {"a": 0}, 3) == 0.0


@pytest.mark.parametrize("fn", [precision_at_k, recall_at_k])
def test_non_positive_k_rejected(fn):
    with pytest.raises(ValueError):
        fn(RANKING, RELEVANT, 0)


def test_rel_threshold_changes_binary_metrics_not_ndcg():
    loose = evaluate_query(RANKING, JUDGMENTS, (3,), rel_threshold=1)
    strict = evaluate_query(RANKING, JUDGMENTS, (3,), rel_threshold=2)
    assert loose["p@3"] == pytest.approx(2 / 3)
    assert strict["p@3"] == pytest.approx(1 / 3)
    assert loose["ndcg@3"] == strict["ndcg@3"]


def test_evaluate_run_skips_missing_and_unjudged_queries():
    qrels = {"q1": {"a": 1}, "q2": {"b": 0}, "q3": {"c": 2}}
    run = {"q1": ["a"], "q4": ["z"]}
    result = evaluate_run(qrels, run, ks=(1,))
    assert result.skipped_no_relevant == ["q2"]
    assert result.missing_from_run == ["q3"]
    assert result.unjudged_queries == ["q4"]
    assert set(result.per_query) == {"q1", "q3"}
    assert result.per_query["q3"]["map"] == 0.0
    assert result.means["map"] == pytest.approx(0.5)


def test_evaluate_run_with_nothing_to_score():
    result = evaluate_run({}, {}, ks=(1,))
    assert result.means["map"] == 0.0
    assert result.to_dict()["queries_evaluated"] == 0
