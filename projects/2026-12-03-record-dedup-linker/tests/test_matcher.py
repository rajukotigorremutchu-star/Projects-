import pytest

from dedupkit.matcher import (
    BlockingKey, FieldRule, MatchConfig, UnionFind, candidate_pairs,
    deduplicate, default_config, score_pair,
)


def _config(**kw):
    return MatchConfig(
        rules=[FieldRule("name", "jaro_winkler", 1.0), FieldRule("city", "exact", 1.0)],
        blocking=[BlockingKey("city", lambda r: r.get("city", ""))],
        **kw,
    )


def test_missing_fields_are_renormalised_away():
    rules = [FieldRule("name", "exact", 1.0), FieldRule("city", "exact", 3.0)]
    score, fields = score_pair({"name": "ann", "city": ""}, {"name": "ann", "city": "rome"}, rules)
    assert score == 1.0
    assert fields == {"name": 1.0}


def test_no_comparable_fields_scores_zero():
    rules = [FieldRule("name", "exact", 1.0)]
    assert score_pair({}, {}, rules) == (0.0, {})


def test_blocking_limits_candidates_and_skips_large_blocks():
    recs = [{"id": str(i), "name": "x", "city": "a"} for i in range(5)]
    recs.append({"id": "9", "name": "x", "city": "b"})
    pairs, skipped = candidate_pairs(recs, _config(max_block_size=4))
    assert pairs == set()
    assert skipped == ["city=a (5 records)"]
    pairs, skipped = candidate_pairs(recs, _config())
    assert len(pairs) == 10 and not skipped


def test_union_find_is_transitive_and_stable():
    uf = UnionFind(["c", "b", "a", "d"])
    uf.union("c", "b")
    uf.union("b", "a")
    assert uf.groups() == [["a", "b", "c"], ["d"]]


def test_decision_bands():
    recs = [
        {"id": "1", "name": "anna", "city": "rome"},
        {"id": "2", "name": "anna", "city": "rome"},
        {"id": "3", "name": "zed", "city": "rome"},
    ]
    result = deduplicate(recs, _config(match_threshold=0.9, review_threshold=0.5))
    decisions = {(p.left, p.right): p.decision for p in result.pairs}
    assert decisions[("1", "2")] == "match"
    assert decisions[("1", "3")] == "review"  # city agrees, name does not
    assert result.clusters == [["1", "2"], ["3"]]


def test_rejects_bad_config_and_duplicate_ids():
    with pytest.raises(ValueError):
        FieldRule("x", "cosine", 1.0)
    with pytest.raises(ValueError):
        _config(match_threshold=0.5, review_threshold=0.9)
    with pytest.raises(ValueError):
        deduplicate([{"id": "1"}, {"id": "1"}], _config())


def test_default_config_matches_nickname_and_gmail_variants():
    a = {"id": "a", "first_name": "Bob", "last_name": "Smith",
         "email": "r.smith@gmail.com", "postcode": "10001"}
    b = {"id": "b", "first_name": "Robert", "last_name": "Smith",
         "email": "rsmith+x@gmail.com", "postcode": "10001"}
    result = deduplicate([a, b], default_config())
    assert result.clusters == [["a", "b"]]
