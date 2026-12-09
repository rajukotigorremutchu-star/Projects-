from ctxpack.shaping import TRUNCATION_MARKER, jaccard, shingles, truncate_to_tokens
from ctxpack.tokens import estimate_tokens, word_count


def test_estimate_counts_word_blocks_and_punctuation():
    assert estimate_tokens("") == 0
    assert estimate_tokens("cat") == 1
    assert estimate_tokens("elephant") == 2  # 8 chars -> 2 blocks of 4
    assert estimate_tokens("elephants") == 3
    assert estimate_tokens("hi, there!") == 5  # hi , the+re !


def test_estimate_is_deterministic_and_monotonic_in_appended_text():
    base = "Restart the worker after a deploy."
    assert estimate_tokens(base) == estimate_tokens(base)
    assert estimate_tokens(base + " Then check status.") > estimate_tokens(base)


def test_truncate_returns_text_unchanged_when_it_fits():
    assert truncate_to_tokens("one two three", 10, word_count) == "one two three"


def test_truncate_cuts_at_sentence_boundary():
    text = "First sentence here. Second sentence here. Third one."
    out = truncate_to_tokens(text, 6, word_count)
    assert out == "First sentence here." + TRUNCATION_MARKER
    assert word_count(out) <= 6


def test_truncate_falls_back_to_words_when_no_sentence_fits():
    text = "a very long single sentence without any stop at all"
    out = truncate_to_tokens(text, 4, word_count)
    assert out == "a very long" + TRUNCATION_MARKER


def test_truncate_returns_empty_when_nothing_fits():
    assert truncate_to_tokens("alpha beta", 1, word_count) == ""


def test_shingles_and_jaccard():
    a = shingles("the cat sat on the mat")
    b = shingles("The cat sat on the mat!")
    c = shingles("dogs bark loudly at night")
    assert jaccard(a, b) == 1.0
    assert jaccard(a, c) == 0.0
    assert shingles("two words") == frozenset([("two", "words")])
    assert jaccard(frozenset(), frozenset()) == 1.0
