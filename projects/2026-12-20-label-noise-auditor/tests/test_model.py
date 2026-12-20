import math

import pytest

from labelaudit.model import NaiveBayes, out_of_fold_proba, stratified_folds, tokenize


def test_tokenize_drops_stopwords_and_adds_bigrams():
    assert tokenize("The App crashes on login", bigrams=False) == ["app", "crashes", "login"]
    assert "app_crashes" in tokenize("The App crashes on login")


def test_naive_bayes_probabilities_sum_to_one_and_pick_obvious_class():
    nb = NaiveBayes().fit(["refund my charge", "refund the invoice", "parcel is late", "late parcel"],
                          ["billing", "billing", "shipping", "shipping"])
    p = nb.predict_proba("refund please")
    assert math.isclose(sum(p.values()), 1.0)
    assert p["billing"] > 0.5
    # Unknown words fall back to the prior.
    q = nb.predict_proba("zzzz qqqq")
    assert math.isclose(q["billing"], 0.5, abs_tol=0.05)


def test_naive_bayes_rejects_bad_input():
    with pytest.raises(ValueError):
        NaiveBayes(alpha=0)
    with pytest.raises(ValueError):
        NaiveBayes().fit([], [])
    with pytest.raises(RuntimeError):
        NaiveBayes().predict_proba("x")


def test_stratified_folds_balance_each_class():
    labels = ["a"] * 10 + ["b"] * 5
    folds = stratified_folds(labels, 5, seed=1)
    for f in range(5):
        assert sum(1 for y, g in zip(labels, folds) if y == "a" and g == f) == 2
        assert sum(1 for y, g in zip(labels, folds) if y == "b" and g == f) == 1
    assert folds == stratified_folds(labels, 5, seed=1)  # deterministic
    with pytest.raises(ValueError):
        stratified_folds(labels, 1)


def test_out_of_fold_row_is_not_memorised():
    # A row whose text belongs to class a but is labeled b: in-sample NB would
    # partly memorise it; out-of-fold it must look like class a.
    texts = ["refund charge invoice"] * 6 + ["parcel courier late"] * 6
    labels = ["a"] * 6 + ["b"] * 6
    labels[0] = "b"
    classes, probs = out_of_fold_proba(texts, labels, k=3)
    assert classes == ["a", "b"]
    assert probs[0][0] > 0.9
    assert all(len(p) == 2 for p in probs)


def test_out_of_fold_needs_two_classes():
    with pytest.raises(ValueError):
        out_of_fold_proba(["x", "y"], ["a", "a"])
