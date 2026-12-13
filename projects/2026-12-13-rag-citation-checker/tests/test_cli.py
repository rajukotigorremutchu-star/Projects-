import json
from pathlib import Path

from citecheck.cli import main

DATA = Path(__file__).resolve().parent.parent / "data" / "webhook_faq.json"


def test_sample_grounded_passes(capsys):
    assert main(["check", str(DATA), "--answer", "grounded"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("grounded: PASS")


def test_sample_hallucinated_fails_with_every_kind_of_problem(capsys):
    assert main(["check", str(DATA), "--answer", "hallucinated", "--format", "json"]) == 1
    report = json.loads(capsys.readouterr().out)["answers"][0]
    got = [s["verdict"] for s in report["sentences"]]
    assert got == [
        "number_mismatch",
        "negation_mismatch",
        "unsupported",
        "unsupported",
        "invalid_citation",
        "uncited",
    ]
    assert "kb-23" in report["sentences"][2]["suggestion"]


def test_unknown_answer_name_is_input_error(capsys):
    assert main(["check", str(DATA), "--answer", "nope"]) == 2
    assert "no answer named nope" in capsys.readouterr().err


def test_bad_input_files(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert main(["check", str(bad)]) == 2
    dup = tmp_path / "dup.json"
    dup.write_text(json.dumps({"sources": [{"id": "a", "text": "x"}, {"id": "a", "text": "y"}], "answers": [{"text": "z"}]}))
    assert main(["check", str(dup)]) == 2
    assert "duplicate source id" in capsys.readouterr().err


def test_invalid_thresholds_are_input_errors(capsys):
    assert main(["check", str(DATA), "--weak", "0.9", "--supported", "0.5"]) == 2
