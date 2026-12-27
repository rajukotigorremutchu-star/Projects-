import pytest

from joinaudit.analyze import analyze
from joinaudit.keys import MissingKeyColumn, collect_keys, read_csv_keys
from tests.conftest import side


def test_null_parts_make_whole_composite_key_null():
    rows = [{"a": "1", "b": "x"}, {"a": "1", "b": ""}, {"a": "NULL", "b": "y"}, {"a": "1", "b": "x"}]
    s = collect_keys(rows, ["a", "b"])
    assert s.rows == 4
    assert s.null_key_rows == 2
    assert s.counts == {("1", "x"): 2}
    assert s.duplicate_keys == 1 and not s.is_unique


def test_missing_key_column_is_reported(tmp_path):
    p = tmp_path / "t.csv"
    p.write_text("id,name\n1,a\n")
    with pytest.raises(MissingKeyColumn, match="customer_id"):
        read_csv_keys(str(p), ["customer_id"])


def test_row_counts_match_brute_force_join():
    lk = ["1", "1", "2", None, "3", "4", "4", "4"]
    rk = ["1", "2", "2", "2", "4", "4", "9", None]
    a = analyze(side(lk), side(rk))
    inner = sum(1 for x in lk for y in rk if x is not None and x == y)
    left_unmatched = sum(1 for x in lk if x is None or x not in rk)
    right_unmatched = sum(1 for y in rk if y is None or y not in lk)
    assert a.inner_rows == inner == 2 + 3 + 6
    assert a.left_join_rows == inner + left_unmatched
    assert a.right_join_rows == inner + right_unmatched
    assert a.full_join_rows == inner + left_unmatched + right_unmatched
    assert a.matched_keys == 3 and a.left_only_keys == 1 and a.right_only_keys == 1


@pytest.mark.parametrize(
    "lk, rk, expected",
    [
        (["1", "2"], ["1", "2"], "1:1"),
        (["1", "2"], ["1", "1", "2"], "1:N"),
        (["1", "1", "2"], ["1", "2"], "N:1"),
        (["1", "1"], ["1", "1"], "M:N"),
        (["1"], ["2"], "none"),
        # duplicates among unmatched keys do not change the relationship
        (["1", "7", "7"], ["1", "8", "8"], "1:1"),
    ],
)
def test_cardinality(lk, rk, expected):
    assert analyze(side(lk), side(rk)).cardinality == expected


def test_hot_keys_and_skew_share():
    a = analyze(side(["a"] * 4 + ["b"]), side(["a", "a", "b"]), top=1)
    assert [h.key for h in a.hot_keys] == [("a",)]
    assert a.hot_keys[0].output_rows == 8
    assert a.top_key_share == pytest.approx(8 / 9)
    assert a.fanout == pytest.approx(9 / 5)


def test_arity_mismatch_rejected():
    left = collect_keys([{"a": "1", "b": "2"}], ["a", "b"])
    right = collect_keys([{"a": "1"}], ["a"])
    with pytest.raises(ValueError, match="arity"):
        analyze(left, right)


def test_empty_sides():
    a = analyze(side([]), side([]))
    assert a.inner_rows == 0 and a.fanout == 0.0 and a.cardinality == "none"
