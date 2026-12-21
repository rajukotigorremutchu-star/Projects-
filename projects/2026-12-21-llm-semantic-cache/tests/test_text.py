from semcache.text import cosine, guard_conflicts, normalize, signature, vectorize


def test_normalize_folds_case_whitespace_punctuation_and_zero_width():
    assert normalize("  How do I\tRESET my\u200b password?? ") == "how do i reset my password"
    assert normalize("ｈｅｌｌｏ") == "hello"  # NFKC full-width fold


def test_vectors_are_unit_length_and_deterministic():
    v = vectorize("How do I reset my password?")
    assert abs(sum(x * x for x in v.values()) - 1.0) < 1e-9
    assert v == vectorize("How do I reset my password?")
    assert vectorize("") == {}


def test_paraphrase_and_typo_score_higher_than_unrelated():
    base = vectorize("How do I reset my password?")
    para = cosine(base, vectorize("How can I reset the password for my account?"))
    typo = cosine(base, vectorize("how do i reset my pasword"))
    other = cosine(base, vectorize("How do I change my email address?"))
    assert para > 0.75 and typo > 0.6
    assert other < 0.2
    assert abs(cosine(base, base) - 1.0) < 1e-9


def test_signature_extracts_numbers_quotes_and_negation():
    sig = signature('Do not translate "good morning" for order 1,234')
    assert sig.numbers == ("1234",)
    assert sig.quoted == ("good morning",)
    assert sig.negated is True
    assert signature("Don’t cancel").negated is True  # curly apostrophe


def test_guard_conflicts_lists_every_reason():
    a = signature('Translate "hi" for order 1')
    b = signature('Do not translate "bye" for order 2')
    assert guard_conflicts(a, b) == ["number_mismatch", "quoted_mismatch", "negation_mismatch"]
    assert guard_conflicts(a, signature('translate "hi" for order 1')) == []
