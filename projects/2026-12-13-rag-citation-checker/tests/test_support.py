import pytest

from citecheck.support import best_evidence, rank_sources, score_window, windows

SOURCE = "Deliveries are retried 5 times. The first retry waits 30 seconds. Signatures use HMAC."


def test_windows_cover_single_and_pairs():
    w = windows(SOURCE, size=2)
    assert len(w) == 3 + 2
    assert w[0] == "Deliveries are retried 5 times."
    assert w[3] == "Deliveries are retried 5 times. The first retry waits 30 seconds."


def test_score_exact_copy_is_one():
    score, uni, bi = score_window("Deliveries are retried 5 times.", SOURCE)
    assert (score, uni, bi) == (1.0, 1.0, 1.0)


def test_score_shuffled_words_loses_bigram_credit():
    score, uni, bi = score_window("Times 5 retried deliveries.", "Deliveries are retried 5 times.")
    assert uni == 1.0
    assert bi == 0.0
    assert score == pytest.approx(0.7)


def test_score_empty_claim_is_zero():
    assert score_window("It is.", SOURCE) == (0.0, 0.0, 0.0)


def test_best_evidence_picks_matching_window_and_flags_numbers():
    ev = best_evidence("The first retry waits 60 seconds.", "S1", SOURCE)
    assert ev.snippet == "The first retry waits 30 seconds."
    assert ev.missing_numbers == ("60",)
    assert not ev.negation_mismatch


def test_best_evidence_negation_mismatch():
    ev = best_evidence("Deliveries are not retried.", "S1", SOURCE)
    assert ev.negation_mismatch


def test_rank_sources_orders_by_score_then_id():
    ranked = rank_sources("Signatures use HMAC.", {"b": SOURCE, "a": "Unrelated text about billing.", "c": SOURCE})
    assert [e.source_id for e in ranked] == ["b", "c", "a"]
