import json

import pytest

from modelduel.cli import main
from modelduel.compare import compare, gate, paired_bootstrap
from modelduel.data import Paired, load_paired


def test_bootstrap_is_seeded_and_zero_for_identical_models():
    y = [0, 1, 1, 0, 1, 0, 0, 1]
    s = [0.2, 0.7, 0.4, 0.6, 0.9, 0.1, 0.3, 0.55]
    one = paired_bootstrap(y, s, s, 0.5, reps=200, seed=3)
    assert all(v == (0.0, 0.0) for v in one.values())
    t = [0.3, 0.6, 0.6, 0.4, 0.8, 0.2, 0.5, 0.45]
    assert paired_bootstrap(y, s, t, 0.5, 200, 5) == paired_bootstrap(y, s, t, 0.5, 200, 5)


def test_sample_v2_is_better_on_auc(sample_csv):
    r = compare(load_paired(sample_csv, "label", "model_v1", "model_v2"), reps=300)
    assert r.verdict == "B better"
    assert r.delong.p < 0.01
    assert gate(r, "superior")[0]
    # improvements are oriented: Brier got lower, which counts as positive
    brier = r.intervals["brier"]
    assert brier.value_b < brier.value_a and brier.improvement > 0


def test_sample_lite_depends_on_margin(sample_csv):
    d = load_paired(sample_csv, "label", "model_v1", "model_lite")
    wide = compare(d, margin=0.02, reps=300)
    tight = compare(d, margin=0.01, reps=300)
    assert wide.verdict == tight.verdict == "inconclusive"
    assert gate(wide, "noninferior")[0] and not gate(tight, "noninferior")[0]
    assert not gate(wide, "superior")[0]


def test_primary_bootstrap_metric_and_swap_symmetry(sample_csv):
    ab = compare(load_paired(sample_csv, "label", "model_v1", "model_v2"), primary="f1", reps=300)
    ba = compare(load_paired(sample_csv, "label", "model_v2", "model_v1"), primary="f1", reps=300)
    assert ab.primary_interval.method == "bootstrap"
    assert ab.intervals["f1"].improvement == pytest.approx(-ba.intervals["f1"].improvement)
    assert ab.delong.diff == pytest.approx(-ba.delong.diff)


def test_small_data_notes_and_bad_args():
    y = [0, 1] * 5
    r = compare(Paired(y, [0.2, 0.8] * 5, [0.3, 0.7] * 5, "a", "b"), reps=100)
    assert any("disagree on correctness" in n for n in r.notes)
    assert any("fewer than 30" in n for n in r.notes)
    with pytest.raises(ValueError, match="unknown metric"):
        compare(Paired(y, y, y, "a", "b"), primary="logloss")
    with pytest.raises(ValueError, match="margin"):
        compare(Paired(y, y, y, "a", "b"), margin=-1)


def test_cli_exit_codes_and_json(sample_csv, capsys, write_csv):
    base = ["compare", "--data", sample_csv, "--a", "model_v1", "--reps", "200"]
    assert main(base + ["--b", "model_v2", "--require", "superior"]) == 0
    assert "gate superior: PASS" in capsys.readouterr().out
    assert main(base + ["--b", "model_lite", "--require", "noninferior", "--margin", "0.01"]) == 1
    assert main(base + ["--b", "model_lite", "--json"]) == 0
    capsys.readouterr()
    assert main(base + ["--b", "nope"]) == 2
    assert "missing column" in capsys.readouterr().err
    bad = write_csv("label,x,y\n1,0.1,0.2\n0,x,0.3\n")
    assert main(["compare", "--data", bad, "--a", "x", "--b", "y"]) == 2


def test_cli_json_document(sample_csv, capsys):
    rc = main(["compare", "--data", sample_csv, "--a", "model_v1", "--b", "model_v2",
               "--reps", "200", "--json", "--require", "superior"])
    doc = json.loads(capsys.readouterr().out)
    assert rc == 0 and doc["gate"]["passed"] is True
    assert doc["verdict"] == "B better" and doc["intervals"]["auc"]["method"] == "delong"
