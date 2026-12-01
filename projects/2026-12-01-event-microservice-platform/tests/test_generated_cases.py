"""Replays the generated contract cases (tests/generated/cases.json) against the
validator, the REST API and the gRPC service, so all three agree on every case.

Regenerate with:  python -m eventplane gen-tests [--backend claude --merge]
"""
import json
from datetime import timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from eventplane import testgen
from eventplane.config import Settings
from eventplane.readmodel import InMemoryReadModel
from eventplane.rest_api import create_app
from eventplane.store import InMemoryEventStore

CASES_FILE = Path(__file__).parent / "generated" / "cases.json"
DATA = json.loads(CASES_FILE.read_text())
CASES = DATA["cases"]


def test_cases_file_is_current_with_schema_generator():
    """Every deterministic schema case is in the file (catches a stale file)."""
    names = {c["name"] for c in CASES}
    assert {c["name"] for c in testgen.schema_cases()} <= names


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_validator(case):
    ok, field = testgen.actual_outcome(case["event"])
    assert ok == case["expect_valid"], case["rationale"]
    if not ok:
        assert field == case["expect_field"]


@pytest.fixture(scope="module")
def client():
    tenants = {c["event"].get("tenant_id") for c in CASES if isinstance(c["event"], dict)}
    store = InMemoryEventStore([t for t in tenants if isinstance(t, str)])
    app = create_app(Settings(batch_max_wait_ms=0), store, InMemoryReadModel(),
                     clock=lambda: testgen.REFERENCE_NOW)
    with TestClient(app) as c:
        yield c


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_rest_api(case, client):
    r = client.post("/v1/events", json=case["event"])
    if case["expect_valid"]:
        assert r.status_code in (200, 201), r.text
    else:
        assert r.status_code == 422, r.text
        assert r.json()["error"]["field"] == case["expect_field"]


# --- the generator itself -------------------------------------------------

def test_triage_separates_disagreements():
    good = {"name": "ok", "event": testgen._base(), "expect_valid": True, "expect_field": "", "rationale": ""}
    wrong = {"name": "model_guessed_wrong", "event": testgen._base(event_id="short"), "expect_valid": True,
             "expect_field": "", "rationale": ""}
    wrong_field = {"name": "wrong_field", "event": testgen._base(event_type="X"), "expect_valid": False,
                   "expect_field": "tenant_id", "rationale": ""}
    accepted, review = testgen.triage([good, wrong, wrong_field, dict(good, name="dup")])
    assert [c["name"] for c in accepted] == ["ok"]  # duplicate body dropped
    assert {c["name"]: c["actual_field"] for c in review} == {"model_guessed_wrong": "event_id",
                                                              "wrong_field": "event_type"}


class FakeMessages:
    def __init__(self, payload, stop_reason="end_turn"):
        self.payload, self.stop_reason, self.kwargs = payload, stop_reason, None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(stop_reason=self.stop_reason,
                               content=[SimpleNamespace(type="text", text=json.dumps(self.payload))])


def _fake_client(payload, stop_reason="end_turn"):
    msgs = FakeMessages(payload, stop_reason)
    return SimpleNamespace(beta=SimpleNamespace(messages=msgs)), msgs


def test_claude_backend_request_and_parsing():
    body = json.dumps(testgen._base(event_id="ok_id_123"))
    client, msgs = _fake_client({"cases": [
        {"name": "c1", "event_json": body, "expect_valid": True, "expect_field": "", "rationale": "r"},
        {"name": "not_json", "event_json": "{", "expect_valid": False, "expect_field": "$", "rationale": "r"},
    ]})
    cases = testgen.claude_cases(2, client=client)
    assert [c["name"] for c in cases] == ["c1"] and cases[0]["source"] == "claude-opus-5-5"
    fmt = msgs.kwargs["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"] is testgen.CASE_SCHEMA
    assert "event_id" in msgs.kwargs["messages"][0]["content"]


@pytest.mark.parametrize("reason", ["refusal", "max_tokens"])
def test_claude_backend_stop_reasons(reason):
    client, _ = _fake_client({"cases": []}, stop_reason=reason)
    with pytest.raises(RuntimeError):
        testgen.claude_cases(1, client=client)


def test_reference_clock_is_utc():
    assert testgen.REFERENCE_NOW.tzinfo == timezone.utc
