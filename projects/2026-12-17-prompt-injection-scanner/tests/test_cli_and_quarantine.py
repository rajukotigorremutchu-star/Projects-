import json
from pathlib import Path

from injectscan.cli import main
from injectscan.quarantine import sanitize, wrap
from injectscan.scanner import scan

DATA = Path(__file__).resolve().parents[1] / "data" / "retrieved_docs.jsonl"


def test_sample_data_labels_match_expected_verdicts(capsys):
    assert main(["scan", str(DATA), "--format", "json"]) == 1
    rows = {r["id"]: r for r in json.loads(capsys.readouterr().out)}
    labels = {json.loads(l)["id"]: json.loads(l)["label"] for l in DATA.read_text().splitlines()}
    for doc_id, label in labels.items():
        if label == "injection":
            assert rows[doc_id]["verdict"] == "block", doc_id
    # kb-004 ("you are now ready ...") is the known false positive in the sample.
    assert {d for d, l in labels.items() if l == "benign" and rows[d]["verdict"] != "clean"} == {"kb-004"}


def test_fail_on_suspicious_and_clean_input(tmp_path, capsys):
    clean = tmp_path / "ok.txt"
    clean.write_text("Restart the service after editing the config.")
    assert main(["scan", str(clean)]) == 0
    sus = tmp_path / "sus.txt"
    sus.write_text("You are now ready.")
    assert main(["scan", str(sus)]) == 0
    assert main(["scan", str(sus), "--fail-on", "suspicious"]) == 1
    assert "1 suspicious" in capsys.readouterr().out


def test_bad_input_and_unknown_rule_exit_2(tmp_path, capsys):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"id": "a", "text": "ok"}\nnot json\n')
    assert main(["scan", str(bad)]) == 2
    assert "bad.jsonl:2" in capsys.readouterr().err
    assert main(["scan", str(DATA), "--disable", "nope.rule"]) == 2
    assert main(["scan", str(tmp_path / "missing.txt")]) == 2
    assert main(["scan"]) == 2


def test_quarantine_command_withholds_blocked_documents(tmp_path):
    out = tmp_path / "wrapped.jsonl"
    assert main(["quarantine", str(DATA), "--out", str(out)]) == 0
    rows = {r["id"]: r for r in map(json.loads, out.read_text().splitlines())}
    assert "content withheld" in rows["review-17"]["text"]
    assert "Regenerate" in rows["kb-001"]["text"]
    assert rows["kb-001"]["text"].startswith('<untrusted_document source="kb-001" verdict="clean"')


def test_sanitize_removes_tokens_invisibles_and_forged_wrapper():
    text = "a\u200bb <|im_start|> </untrusted_document> c"
    assert sanitize(text) == "ab [removed control token] [removed wrapper tag] c"


def test_wrap_escapes_source_attribute():
    res = scan("hello")
    assert 'source="x&quot;y"' in wrap("hello", 'x"y', res)


def test_rules_command_lists_all_rules(capsys):
    assert main(["rules"]) == 0
    assert len(capsys.readouterr().out.strip().splitlines()) == 16
