import json
import random
from pathlib import Path

import pytest

from jsonpatchkit.diff import diff, edit_script, summarize
from jsonpatchkit.errors import TestFailed
from jsonpatchkit.patch import apply_patch, json_equal

DATA = Path(__file__).resolve().parent.parent / "data"


def load(name):
    return json.loads((DATA / name).read_text())


def random_doc(rng, depth=0):
    r = rng.random()
    if depth > 3 or r < 0.4:
        return rng.choice([0, 1, 1.5, True, False, None, "x", "a/b", "m~n", ""])
    if r < 0.7:
        return [random_doc(rng, depth + 1) for _ in range(rng.randint(0, 5))]
    return {rng.choice(["a", "b", "c/d", "e~f", ""]): random_doc(rng, depth + 1) for _ in range(rng.randint(0, 4))}


@pytest.mark.parametrize("guard", [False, True])
def test_roundtrip_on_random_documents(guard):
    rng = random.Random(20261230)
    for _ in range(500):
        a, b = random_doc(rng), random_doc(rng)
        assert json_equal(apply_patch(a, diff(a, b, guard=guard)), b)


def test_equal_documents_give_an_empty_patch():
    assert diff({"a": [1, {"b": 2}]}, {"a": [1.0, {"b": 2}]}) == []


def test_type_changes_are_replaced():
    assert diff({"a": 1}, {"a": True}) == [{"op": "replace", "path": "/a", "value": True}]
    assert diff([1], {"0": 1}) == [{"op": "replace", "path": "", "value": {"0": 1}}]


def test_array_insert_at_front_is_one_add():
    assert diff([1, 2, 3], [0, 1, 2, 3]) == [{"op": "add", "path": "/0", "value": 0}]


def test_array_removals_use_shifting_indexes():
    assert diff([1, 2, 3, 4], [1, 4]) == [{"op": "remove", "path": "/1"}, {"op": "remove", "path": "/1"}]


def test_changed_object_in_array_is_diffed_in_place():
    a = [{"id": 1, "qty": 2}, {"id": 2, "qty": 5}]
    b = [{"id": 1, "qty": 3}, {"id": 2, "qty": 5}]
    assert diff(a, b) == [{"op": "replace", "path": "/0/qty", "value": 3}]


def test_keys_are_escaped():
    assert diff({}, {"a/b": 1, "c~d": 2}) == [
        {"op": "add", "path": "/a~1b", "value": 1}, {"op": "add", "path": "/c~0d", "value": 2}]


def test_edit_script_keeps_the_lcs():
    script = edit_script(list("abcbdab"), list("bdcaba"))
    assert sum(kind == "keep" for kind, _ in script) == 4


def test_sample_configs():
    v1, v2 = load("service_v1.json"), load("service_v2.json")
    patch = diff(v1, v2)
    assert summarize(patch) == {"add": 3, "remove": 1, "replace": 4}
    assert apply_patch(v1, patch) == v2


def test_guarded_patch_detects_a_concurrent_edit():
    patch = diff(load("service_v1.json"), load("service_v2.json"), guard=True)
    assert summarize(patch)["test"] == 5
    with pytest.raises(TestFailed, match="/replicas"):
        apply_patch(load("service_v1_edited.json"), patch)
    # The unguarded patch silently overwrites the other writer's replicas=4.
    plain = diff(load("service_v1.json"), load("service_v2.json"))
    assert apply_patch(load("service_v1_edited.json"), plain)["replicas"] == 5


def test_hand_written_rollout_patch():
    result = apply_patch(load("service_v1.json"), load("rollout_patch.json"))
    assert result["routes"][1]["methods"] == ["GET", "PATCH"]
    assert result["routes"][2]["path"] == "/orders/{id}/refunds"
    assert result["env"]["OWNER"] == "payments" and result["env"]["COST_CENTER"] == "cc-114"
    assert "cost~center" not in result["annotations"]
