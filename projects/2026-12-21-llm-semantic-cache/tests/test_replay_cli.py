import json
from pathlib import Path

import pytest

from semcache.cli import main
from semcache.replay import Request, load_log, replay, sweep

DATA = Path(__file__).resolve().parent.parent / "data" / "requests.jsonl"


def reqs(*rows):
    return [Request(t=i, prompt=p, intent=k) for i, (p, k) in enumerate(rows)]


def test_replay_counts_true_false_and_missed():
    log = reqs(
        ("How do I reset my password?", "reset"),
        ("how do i reset my password", "reset"),           # exact hit
        ("What are your opening hours?", "hours"),
        ("What are the opening hours on Sunday?", "sunday"),  # false hit at 0.7
        ("When do you open?", "hours"),                     # missed reuse
    )
    r = replay(log, threshold=0.7)
    assert (r.exact_hits, r.semantic_hits, r.false_hits, r.missed_reuse) == (1, 1, 1, 1)
    assert r.false_hit_rate == 0.5 and r.llm_calls == 3
    assert r.false_hit_examples[0]["served_intent"] == "hours"


def test_guard_save_counted():
    r = replay(reqs(("Refund order 1234", "r1234"), ("Refund order 9012", "r9012")), threshold=0.5)
    assert r.hits == 0 and r.guard_blocks == 1 and r.guard_saves == 1


def test_sample_log_guards_reduce_false_hits():
    log = load_log(DATA)
    assert len(log) == 48
    guarded = replay(log, threshold=0.7)
    unguarded = replay(log, threshold=0.7, guards=False)
    assert guarded.false_hits < unguarded.false_hits
    assert guarded.guard_saves > 0


def test_sweep_recommends_most_hits_within_budget():
    reports, best = sweep(load_log(DATA), [0.5, 0.7, 0.85, 0.95], max_false_hit_rate=0.0)
    assert best is not None and best.false_hit_rate == 0.0
    assert all(r.hits <= best.hits for r in reports if r.false_hit_rate == 0.0)
    _, none = sweep(load_log(DATA), [0.5], max_false_hit_rate=0.0)
    assert none is None


def test_load_log_reports_bad_line(tmp_path):
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"t": 0, "prompt": "x", "intent": "a"}\n{"t": 1}\n')
    with pytest.raises(ValueError, match=":2:"):
        load_log(bad)


def test_cli_replay_json_and_gate(capsys):
    assert main(["replay", str(DATA), "--threshold", "0.85", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["requests"] == 48 and out["false_hits"] == 0
    assert main(["replay", str(DATA), "--threshold", "0.5", "--fail-above", "0"]) == 1


def test_cli_sweep_and_bad_input(capsys, tmp_path):
    assert main(["sweep", str(DATA), "--thresholds", "0.7,0.85"]) == 0
    assert "<- recommended" in capsys.readouterr().out
    assert main(["sweep", str(DATA), "--thresholds", "0.5"]) == 1
    assert main(["replay", str(tmp_path / "missing.jsonl")]) == 2
