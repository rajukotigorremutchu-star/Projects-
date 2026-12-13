from citecheck.text import (
    content_tokens,
    extract_citations,
    has_negation,
    numbers,
    parse_answer,
    split_sentences,
    stem,
)


def test_split_sentences_basic_and_abbreviation():
    text = "First claim here. Second one, e.g. Like this. Third!"
    assert split_sentences(text) == ["First claim here.", "Second one, e.g. Like this.", "Third!"]


def test_leading_citation_moves_to_previous_sentence():
    assert split_sentences("Fact one. [S1] Fact two [S2].") == ["Fact one. [S1]", "Fact two [S2]."]


def test_citation_only_piece_is_not_a_sentence():
    assert split_sentences("Fact one. [S1][S2]") == ["Fact one. [S1][S2]"]


def test_extract_citations_groups_and_order():
    clean, ids = extract_citations("Retries back off [S2, S1] and stop [S2][kb-9].")
    assert clean == "Retries back off and stop."
    assert ids == ("S2", "S1", "kb-9")


def test_parse_answer_indexes_and_citations():
    sents = parse_answer("A is true [S1]. B is true.")
    assert [s.index for s in sents] == [0, 1]
    assert sents[0].citations == ("S1",)
    assert sents[1].citations == ()


def test_stem_is_small_and_safe():
    assert stem("retries") == "retry"
    assert stem("retried") == "retri"
    assert stem("delivering") == "deliver"
    assert stem("access") == "access"
    assert stem("bus") == "bus"


def test_content_tokens_drop_stopwords_and_negations():
    assert content_tokens("The service doesn't retry the failed deliveries") == ["service", "retry", "fail", "delivery"]


def test_has_negation():
    assert has_negation("It is not retried")
    assert has_negation("It doesn’t retry")
    assert not has_negation("It is retried")


def test_numbers_normalized():
    assert numbers("1,000 requests, 2.50 dollars, 30% and 7") == {"1000", "2.5", "30%", "7"}
    assert numbers("HMAC-SHA256 and v1.2") == set()
