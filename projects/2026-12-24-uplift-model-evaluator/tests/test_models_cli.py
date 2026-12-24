import json
import math

import pytest

from upliftkit.cli import main
from upliftkit.metrics import normalized_qini
from upliftkit.models import MODELS, LogisticRegression, make_model
from conftest import DATA


def corr(a, b):
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return cov / math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))


def test_logistic_regression_separates_and_is_deterministic():
    X = [[i / 10] for i in range(-20, 21)]
    y = [1 if x[0] > 0 else 0 for x in X]
    a = LogisticRegression().fit(X, y).predict_proba([[-1.5], [1.5]])
    b = LogisticRegression().fit(X, y).predict_proba([[-1.5], [1.5]])
    assert a == b
    assert a[0] < 0.2 and a[1] > 0.8


def test_weights_shift_the_fit():
    X = [[0.0], [0.0]]
    p_plain = LogisticRegression(epochs=2000).fit(X, [1, 0]).predict_proba([[0.0]])[0]
    p_weighted = LogisticRegression(epochs=2000).fit(X, [1, 0], [3.0, 1.0]).predict_proba([[0.0]])[0]
    assert p_plain == pytest.approx(0.5, abs=0.01)
    assert p_weighted == pytest.approx(0.75, abs=0.02)


@pytest.mark.parametrize("name", sorted(MODELS))
def test_models_recover_true_uplift_ordering(sim, name):
    model = make_model(name, epochs=200).fit(sim["train"])
    pred = model.predict_uplift(sim["test"].X)
    assert corr(pred, sim["true_uplift"]) > 0.6
    assert normalized_qini(pred, sim["test"].t, sim["test"].y) > 0.05


def test_ranking_by_true_uplift_beats_random(sim):
    q = normalized_qini(sim["true_uplift"], sim["test"].t, sim["test"].y)
    assert q > 0.05


def test_unknown_model_name():
    with pytest.raises(ValueError, match="unknown model"):
        make_model("forest")


def test_cli_on_sample_data_with_gate_and_json(tmp_path, capsys):
    out = tmp_path / "report.json"
    code = main(["evaluate", "--train", f"{DATA}/train.csv", "--test", f"{DATA}/test.csv",
                 "--epochs", "150", "--min-qini", "0.05", "--json", str(out)])
    text = capsys.readouterr().out
    assert code == 0
    assert "deciles for" in text and "OK: best normalized Qini" in text
    report = json.loads(out.read_text())
    assert set(report["models"]) == set(MODELS)
    assert len(report["models"][report["best_model"]]["bins"]) == 10


def test_cli_gate_fails_and_bad_input_exits_2(tmp_path, capsys):
    args = ["evaluate", "--train", f"{DATA}/train.csv", "--test", f"{DATA}/test.csv",
            "--models", "t_learner", "--epochs", "100"]
    assert main(args + ["--min-qini", "0.99"]) == 1
    bad = tmp_path / "bad.csv"
    bad.write_text("recency_days,treatment,outcome\n1,1,0\n")
    assert main(["evaluate", "--train", str(bad), "--test", str(bad)]) == 2
    assert main(args[:5] + ["--models", "forest"]) == 2
    assert "error:" in capsys.readouterr().err
