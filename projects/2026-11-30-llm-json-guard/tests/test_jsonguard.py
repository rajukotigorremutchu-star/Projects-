import json
from pathlib import Path

import pytest

from jsonguard import ScriptedModel, SchemaError, check_schema, generate, parse_llm_json, validate
from jsonguard.cli import evaluate, load_schema, main
from jsonguard.extract import extract_candidate
from jsonguard.repair import repair

DATA = Path(__file__).resolve().parent.parent / "data"
SCHEMA = load_schema(DATA / "ticket.schema.json")
GOOD = {"ticket_id": "T-0001", "priority": "low", "category": "bug",
        "summary": "Something broke", "tags": [], "needs_human": False}


def cases():
    return [json.loads(l) for l in (DATA / "replies.jsonl").read_text().splitlines() if l.strip()]


def test_sample_eval_matches_expected():
    expected = json.loads((DATA / "expected_eval.json").read_text())
    assert evaluate(SCHEMA, cases()) == expected


def test_strict_json_needs_no_repairs():
    r = parse_llm_json('{"a": [1, 2]}')
    assert r.ok and r.strict and r.repairs == [] and r.value == {"a": [1, 2]}


@pytest.mark.parametrize("text, value, repair_name", [
    ('{"a": 1,}', {"a": 1}, "trailing_commas"),
    ("{'a': 'it\\'s'}", {"a": "it's"}, "single_quotes"),
    ('{"a": True, "b": None}', {"a": True, "b": None}, "python_literals"),
    ('{a: 1, b_2: "x"}', {"a": 1, "b_2": "x"}, "unquoted_keys"),
    ('{"a": 1 // note\n}', {"a": 1}, "comments"),
    ('{"a": [1, {"b": 2', {"a": [1, {"b": 2}]}, "closed_brackets"),
    ('{"a": "unfinished', {"a": "unfinished"}, "unterminated_string"),
    ('{“a”: 1}', {"a": 1}, "smart_quotes"),
])
def test_each_repair(text, value, repair_name):
    r = parse_llm_json(text)
    assert r.ok, r.error
    assert r.value == value
    assert repair_name in r.repairs


def test_repair_leaves_string_contents_alone():
    text = '{"note": "keep // this, and True and {a: b,}",}'
    r = parse_llm_json(text)
    assert r.value == {"note": "keep // this, and True and {a: b,}"}
    assert r.repairs == ["trailing_commas"]


def test_extract_ignores_brackets_in_prose_strings():
    cand, notes = extract_candidate('Result: {"msg": "use } carefully"} done')
    assert cand == '{"msg": "use } carefully"}'
    assert notes == ["surrounding_text"]


def test_truncated_fence_is_handled():
    r = parse_llm_json('```json\n{"a": [1, 2')
    assert r.value == {"a": [1, 2]}
    assert {"code_fence", "closed_brackets"} <= set(r.repairs)


def test_nan_and_garbage_are_rejected():
    assert not parse_llm_json('{"a": NaN}').ok
    assert not parse_llm_json("no json here").ok
    assert not parse_llm_json('{"a": }').ok


def test_unicode_escapes_survive_repair():
    out, _ = repair("{'a': '\\u00e9t\\u00e9'}")
    assert json.loads(out) == {"a": "été"}


def test_validate_reports_paths():
    bad = dict(GOOD, tags=["ok", 3], summary="x")
    errors = validate(bad, SCHEMA)
    assert "$.tags[1]: expected string, got int" in errors
    assert "$.summary: shorter than 5 characters" in errors


def test_validate_bool_is_not_integer():
    assert validate(True, {"type": "integer"}) == ["$: expected integer, got bool"]
    assert validate(3, {"type": "number", "maximum": 2}) == ["$: 3 is above maximum 2"]
    assert validate(None, {"type": ["string", "null"]}) == []


def test_good_record_is_valid():
    assert validate(GOOD, SCHEMA) == []


@pytest.mark.parametrize("schema", [
    {"type": "obj"},
    {"type": "string", "maxlength": 3},
    {"type": "string", "pattern": "("},
    {"properties": {"a": {"minimun": 1}}},
    {"required": ["b"], "properties": {}, "additionalProperties": False},
])
def test_bad_schemas_are_rejected(schema):
    with pytest.raises(SchemaError):
        check_schema(schema)


def test_generate_retries_with_feedback():
    script = json.loads((DATA / "retry_script.json").read_text())
    model = ScriptedModel(script["replies"])
    result = generate(model, script["prompt"], SCHEMA)
    assert result.ok and result.value["priority"] == "high"
    assert len(result.attempts) == 2
    assert "'urgent' is not one of" in model.prompts[1]
    assert model.prompts[1].startswith(script["prompt"])


def test_generate_gives_up_after_max_attempts():
    model = ScriptedModel(["nope", "still nope"])
    result = generate(model, "p", SCHEMA, max_attempts=2)
    assert not result.ok and result.value is None
    assert [a.errors for a in result.attempts] == [["no JSON object or array found"]] * 2


def test_generate_first_try_success_calls_model_once():
    model = ScriptedModel([json.dumps(GOOD)])
    assert generate(model, "p", SCHEMA).ok
    assert len(model.prompts) == 1


def test_cli_check_exit_codes(tmp_path, capsys):
    good = tmp_path / "good.txt"
    good.write_text("```json\n" + json.dumps(GOOD) + "\n```")
    assert main(["check", str(DATA / "ticket.schema.json"), str(good)]) == 0
    bad = tmp_path / "bad.txt"
    bad.write_text('{"ticket_id": "T-1"}')
    assert main(["check", str(DATA / "ticket.schema.json"), str(bad)]) == 1
    assert main(["check", str(tmp_path / "missing.json"), str(bad)]) == 2
    capsys.readouterr()


def test_cli_retry(capsys):
    code = main(["retry", str(DATA / "ticket.schema.json"), str(DATA / "retry_script.json")])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] and len(out["attempts"]) == 2
