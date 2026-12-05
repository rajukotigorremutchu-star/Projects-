import json
from pathlib import Path

from redactkit.cli import main

DATA = Path(__file__).resolve().parent.parent / "data"


def load(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def test_scan_sample(capsys):
    assert main(["scan", str(DATA / "messages.jsonl")]) == 0
    out = capsys.readouterr().out
    assert "5/7 records contain personal data" in out
    assert main(["scan", str(DATA / "messages.jsonl"), "--fail-on-find"]) == 1


def test_redact_then_restore_sample(tmp_path):
    red, vault, rest = tmp_path / "red.jsonl", tmp_path / "vault.json", tmp_path / "rest.jsonl"
    assert main(["redact", str(DATA / "messages.jsonl"), "--output", str(red), "--vault", str(vault)]) == 0
    redacted = load(red)
    joined = " ".join(r["text"] for r in redacted)
    for secret in ("priya.n@example.com", "4111 1111 1111 1111", "123-45-6789", "203.0.113.42"):
        assert secret not in joined
    assert redacted[2]["text"] == "Also send the receipt to [EMAIL_1], not [EMAIL_2]."
    assert redacted[1]["role"] == "user"

    code = main(["restore", str(DATA / "replies.jsonl"), "--output", str(rest), "--vault", str(vault)])
    assert code == 2  # replies.jsonl contains one placeholder the vault never issued
    restored = load(rest)
    assert restored[0]["text"] == ("I've sent a reset link to priya.n@example.com "
                                   "and a code by SMS to +1 415-555-0132.")
    assert "[EMAIL_7]" in restored[3]["text"]


def test_kinds_filter(tmp_path):
    red, vault = tmp_path / "red.jsonl", tmp_path / "vault.json"
    main(["redact", str(DATA / "messages.jsonl"), "--output", str(red), "--vault", str(vault), "--kinds", "email"])
    tokens = json.loads(vault.read_text())["tokens"]
    assert set(tokens) == {"[EMAIL_1]", "[EMAIL_2]"}
