import pytest

from upliftkit.data import DataError, load_csv, summarize
from conftest import DATA


def write(tmp_path, text):
    p = tmp_path / "log.csv"
    p.write_text(text)
    return str(p)


def test_sample_files_load():
    ds = load_csv(f"{DATA}/train.csv")
    assert len(ds) == 4000
    assert ds.feature_names == ["recency_days", "frequency", "tenure_months", "discount_affinity", "email_opens"]
    assert ds.ids[0] == "c11-00000"
    assert 0.35 < ds.treated_share < 0.45


def test_summary_matches_hand_count(tmp_path):
    ds = load_csv(write(tmp_path, "a,treatment,outcome\n1,1,1\n2,1,0\n3,0,0\n4,0,0\n"))
    s = summarize(ds)
    assert (s["treated"], s["control"]) == (2, 2)
    assert s["rate_treated"] == 0.5 and s["rate_control"] == 0.0 and s["ate"] == 0.5


@pytest.mark.parametrize("body, message", [
    ("a,treatment,outcome\n1,2,0\n1,0,0\n", "line 2: treatment must be 0 or 1"),
    ("a,treatment,outcome\n1,1,0\nx,0,0\n", "line 3: a is not numeric"),
    ("a,treatment,outcome\nnan,1,0\n1,0,0\n", "not finite"),
    ("a,treatment,outcome\n1,1,0,9\n", "more fields than the header"),
    ("a,treatment,outcome\n1,1,0\n2,1,1\n", "need both treated and control"),
    ("a,treatment\n1,1\n", "missing column 'outcome'"),
    ("treatment,outcome\n1,0\n0,1\n", "no feature columns"),
    ("a,treatment,outcome\n", "no data rows"),
])
def test_bad_logs_are_rejected_with_reason(tmp_path, body, message):
    with pytest.raises(DataError, match=message):
        load_csv(write(tmp_path, body))


def test_explicit_features_must_exist(tmp_path):
    path = write(tmp_path, "a,b,treatment,outcome\n1,2,1,0\n3,4,0,1\n")
    assert load_csv(path, features=["b"]).X == [[2.0], [4.0]]
    with pytest.raises(DataError, match="unknown feature"):
        load_csv(path, features=["c"])
