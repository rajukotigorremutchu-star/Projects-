from joinaudit.analyze import analyze
from joinaudit.expect import Expectations, check
from joinaudit.nearmiss import find_near_misses, summarize
from tests.conftest import side


def rules(lk, rk):
    return {(m.left_key[0], m.right_key[0]): m.rule
            for m in find_near_misses(analyze(side(lk), side(rk)))}


def test_each_rule_is_attributed_to_the_first_rule_that_fixes_it():
    found = rules([" 7", "AB", "0042", "5.0", "+8.00"], ["7", "ab", "42", "5", "8"])
    assert found == {
        (" 7", "7"): "whitespace",
        ("AB", "ab"): "case",
        ("0042", "42"): "leading_zeros",
        ("5.0", "5"): "numeric_format",
        ("+8.00", "8"): "numeric_format",
    }


def test_orphan_matching_an_already_matched_key_is_reported():
    # '23' matches cleanly, but the '0023' rows are still lost in the join
    assert rules(["23", "0023"], ["23"]) == {("0023", "23"): "leading_zeros"}


def test_right_only_orphans_are_checked_too():
    assert rules(["x"], ["X ", "x"]) == {("x", "X "): "case"}


def test_no_false_near_miss_for_genuinely_different_keys():
    assert rules(["100", "1.5", "abc"], ["10", "15", "abd"]) == {}


def test_summary_counts_rows_per_rule():
    nm = find_near_misses(analyze(side(["0023"] * 4 + [" 1"]), side(["23", "1"])))
    assert summarize(nm) == {
        "leading_zeros": {"pairs": 1, "left_rows": 4, "right_rows": 1},
        "whitespace": {"pairs": 1, "left_rows": 1, "right_rows": 1},
    }


def _checks(lk, rk, **kw):
    return [v.check for v in check(analyze(side(lk, "l"), side(rk, "r")), Expectations(**kw))]


def test_cardinality_expectation_is_an_upper_bound():
    assert _checks(["1", "2"], ["1", "2"], cardinality="N:1") == []
    assert _checks(["1", "1"], ["1"], cardinality="N:1") == []
    assert _checks(["1"], ["1", "1"], cardinality="N:1") == ["cardinality"]
    assert _checks(["1", "1"], ["1", "1"], cardinality="M:N") == []


def test_cardinality_message_names_duplicated_dimension_keys():
    a = analyze(side(["1", "1", "2"], "orders"), side(["1", "2", "2"], "dim"))
    (v,) = check(a, Expectations(cardinality="N:1"))
    assert "dim keys repeated: 2 x2" in v.message


def test_threshold_expectations():
    lk = ["1", "1", "1", "2", None, "9"]
    rk = ["1", "2", "2"]
    assert _checks(lk, rk, max_fanout=1.0) == ["fanout"]
    assert _checks(lk, rk, min_left_match=0.9) == ["left_match"]
    assert _checks(lk, rk, min_right_match=1.0) == []
    assert _checks(lk, rk, max_null_key_rate=0.1) == ["null_keys"]
    assert _checks(lk, rk, max_top_key_share=0.6) == []  # key 1: 3 of 5 rows
    assert _checks(lk, rk, max_top_key_share=0.5) == ["skew"]
