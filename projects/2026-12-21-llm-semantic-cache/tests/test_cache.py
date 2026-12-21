import pytest

from semcache.cache import SemanticCache


def test_exact_hit_after_normalization():
    c = SemanticCache()
    c.store("How do I reset my password?", "A")
    r = c.lookup("how do i  reset my password")
    assert r.kind == "exact" and r.entry.response == "A" and r.score == 1.0


def test_semantic_hit_above_threshold_and_miss_below():
    c = SemanticCache(threshold=0.75)
    c.store("How do I reset my password?", "A")
    assert c.lookup("How can I reset the password for my account?").kind == "semantic"
    assert not c.lookup("How do I change my email address?").hit


def test_number_guard_blocks_reuse_and_reports_reason():
    c = SemanticCache(threshold=0.5)
    c.store("Refund order 1234", "R1")
    r = c.lookup("Refund order 9012")
    assert not r.hit
    assert r.blocked == ["number_mismatch"]
    assert r.blocked_entry.prompt == "Refund order 1234"


def test_negation_guard_and_disabling_guards():
    guarded = SemanticCache(threshold=0.5)
    guarded.store("Cancel my subscription", "C")
    assert guarded.lookup("Do not cancel my subscription").blocked == ["negation_mismatch"]

    unguarded = SemanticCache(threshold=0.5, guards=False)
    unguarded.store("Cancel my subscription", "C")
    assert unguarded.lookup("Do not cancel my subscription").kind == "semantic"


def test_best_candidate_wins():
    c = SemanticCache(threshold=0.3)
    c.store("reset my router", "router")
    c.store("How do I reset my password?", "password")
    assert c.lookup("password reset how").entry.response == "password"


def test_namespaces_are_isolated():
    c = SemanticCache()
    c.store("How do I reset my password?", "v1", namespace="model-a")
    assert not c.lookup("How do I reset my password?", namespace="model-b").hit
    assert c.lookup("How do I reset my password?", namespace="model-a").hit


def test_ttl_expires_entries():
    c = SemanticCache(ttl=100)
    c.store("hello there", "A", now=0)
    assert c.lookup("hello there", now=99).hit
    assert not c.lookup("hello there", now=100).hit
    assert c.expirations == 1 and len(c) == 0


def test_lru_eviction_keeps_recently_used():
    c = SemanticCache(capacity=2)
    c.store("alpha question", "a")
    c.store("beta question", "b")
    c.lookup("alpha question")  # alpha becomes most recent
    c.store("gamma question", "g")  # evicts beta
    assert c.lookup("alpha question").hit
    assert not c.lookup("beta question").hit
    assert c.evictions == 1


def test_restore_replaces_entry_without_growth():
    c = SemanticCache()
    c.store("hello", "old")
    c.store("Hello?", "new")
    assert len(c) == 1 and c.lookup("hello").entry.response == "new"


@pytest.mark.parametrize("kwargs", [{"threshold": 0}, {"threshold": 1.5}, {"capacity": 0}])
def test_invalid_config(kwargs):
    with pytest.raises(ValueError):
        SemanticCache(**kwargs)
