import pytest

from ctxpack.packer import BudgetError, Item, pack
from ctxpack.tokens import word_count


def W(n, word="w"):
    return " ".join([word] * n)


def run(items, budget, **kw):
    kw.setdefault("counter", word_count)
    kw.setdefault("overhead", 0)
    return pack(items, budget, **kw)


def statuses(result):
    return {d.item.id: d.status for d in result.decisions}


def test_pinned_items_always_kept_and_budget_respected():
    items = [
        Item("sys", "system", W(5), pinned=True),
        Item("q", "message", W(3), pinned=True, position=9, role="user"),
        Item("d1", "document", W(10), priority=0.9),
        Item("d2", "document", W(10), priority=0.5),
    ]
    r = run(items, 20)
    assert statuses(r) == {"sys": "included", "q": "included", "d1": "included", "d2": "dropped"}
    assert r.used == 18 and r.used <= r.limit


def test_reserve_output_reduces_limit():
    items = [Item("d1", "document", W(10), priority=1.0)]
    assert statuses(run(items, 15, reserve_output=6))["d1"] == "dropped"
    assert statuses(run(items, 15, reserve_output=5))["d1"] == "included"


def test_pinned_over_budget_raises():
    with pytest.raises(BudgetError):
        run([Item("sys", "system", W(30), pinned=True)], 20)


def test_invalid_inputs():
    with pytest.raises(ValueError):
        run([], 10, reserve_output=10)
    with pytest.raises(ValueError):
        run([Item("a", "document", "x"), Item("a", "document", "y")], 10)
    with pytest.raises(ValueError):
        Item("a", "image", "x")


def test_lower_priority_item_can_fill_leftover_space():
    items = [
        Item("big", "document", W(15), priority=0.9),
        Item("small", "document", W(4), priority=0.1),
    ]
    assert statuses(run(items, 10)) == {"big": "dropped", "small": "included"}


def test_overhead_is_charged_per_kept_item():
    items = [Item("a", "document", W(4), priority=1), Item("b", "document", W(4), priority=0.5)]
    r = run(items, 12, overhead=2)
    assert statuses(r) == {"a": "included", "b": "included"}
    assert r.used == 12
    assert statuses(run(items, 11, overhead=2))["b"] == "dropped"


def test_truncatable_document_is_cut_to_fit():
    text = ". ".join(W(5, f"s{i}") for i in range(6)) + "."
    items = [Item("d", "document", text, priority=1, truncatable=True)]
    r = run(items, 14, min_truncated_tokens=5)
    d = r.decisions[0]
    assert d.status == "truncated"
    assert d.text.endswith("[truncated]")
    assert word_count(d.text) <= 14 and r.used <= r.limit


def test_truncation_skipped_when_room_below_minimum():
    items = [Item("d", "document", W(40), priority=1, truncatable=True)]
    r = run(items, 10, min_truncated_tokens=20)
    assert r.decisions[0].status == "dropped"


def test_near_duplicate_documents_are_dropped_when_enabled():
    base = "restart the worker after rotating the queue secret then check status"
    items = [
        Item("a", "document", base, priority=0.9),
        Item("b", "document", base + " again", priority=0.8),
        Item("c", "document", "quotas are per minute on the shared cluster", priority=0.7),
    ]
    assert statuses(run(items, 100)) == {"a": "included", "b": "included", "c": "included"}
    r = run(items, 100, dedup_threshold=0.8)
    assert statuses(r) == {"a": "included", "b": "dropped", "c": "included"}
    assert "near-duplicate of a" in r.decisions[1].reason


def test_history_is_kept_newest_first_and_contiguous():
    msgs = [Item(f"m{i}", "message", W(n), priority=0.5, position=i, role="user")
            for i, n in enumerate([2, 8, 3])]
    msgs.append(Item("q", "message", W(2), pinned=True, position=3, role="user"))
    r = run(msgs, 8)
    # m2 (3) fits, m1 (8) does not, m0 (2) would fit but would leave a gap
    assert statuses(r) == {"q": "included", "m2": "included", "m1": "dropped", "m0": "dropped"}
    assert r.used == 5
    r = run(msgs, 8, contiguous_history=False)
    assert statuses(r)["m0"] == "included"


def test_to_messages_orders_system_docs_then_history():
    items = [
        Item("q", "message", "what now?", pinned=True, position=2, role="user"),
        Item("d-low", "document", "low doc", priority=0.2),
        Item("sys", "system", "be brief", pinned=True),
        Item("m0", "message", "hello", position=0, role="user"),
        Item("m1", "message", "hi there", position=1, role="assistant"),
        Item("d-high", "document", "high doc", priority=0.9),
    ]
    msgs = run(items, 100).to_messages()
    assert msgs[0]["role"] == "system"
    content = msgs[0]["content"]
    assert content.startswith("be brief")
    assert content.index("[d-high]") < content.index("[d-low]")
    assert [m["content"] for m in msgs[1:]] == ["hello", "hi there", "what now?"]
    assert [m["role"] for m in msgs[1:]] == ["user", "assistant", "user"]
