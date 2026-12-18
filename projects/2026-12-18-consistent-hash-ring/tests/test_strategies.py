from collections import Counter

import pytest

from hashring.strategies import STRATEGIES, Jump, Modulo, Rendezvous, Ring, build, jump_bucket


@pytest.mark.parametrize("kind", list(STRATEGIES))
def test_placement_is_deterministic_and_uses_every_node(kind, nodes, keys):
    a, b = build(kind, nodes), build(kind, nodes)
    placed = [a.place(k) for k in keys]
    assert placed == [b.place(k) for k in keys]
    assert set(placed) == set(nodes)


@pytest.mark.parametrize("kind", list(STRATEGIES))
def test_with_and_without_node_return_new_strategies(kind, nodes):
    s = build(kind, nodes)
    grown = s.with_node("n5")
    assert "n5" in grown.nodes and "n5" not in s.nodes
    assert "n1" not in s.without_node("n1").nodes
    with pytest.raises(ValueError):
        s.with_node("n1")
    with pytest.raises(KeyError):
        s.without_node("missing")


@pytest.mark.parametrize("bad", [{}, {"a": 0}, {"a": -1}, {"a": float("nan")}, {"": 1}])
def test_invalid_nodes_are_rejected(bad):
    with pytest.raises(ValueError):
        Ring(bad)


def test_unknown_strategy_is_rejected(nodes):
    with pytest.raises(ValueError, match="unknown strategy"):
        build("maglev", nodes)


@pytest.mark.parametrize("cls", [Ring, Rendezvous])
def test_weighted_strategies_respect_weights(cls, keys):
    s = cls({"small": 1.0, "big": 3.0})
    counts = Counter(s.place(k) for k in keys)
    share = counts["big"] / len(keys)
    assert 0.70 < share < 0.80


@pytest.mark.parametrize("cls", [Modulo, Jump])
def test_unweighted_strategies_ignore_weights(cls, keys):
    s = cls({"small": 1.0, "big": 3.0})
    share = Counter(s.place(k) for k in keys)["big"] / len(keys)
    assert 0.45 < share < 0.55


def test_ring_vnode_count_follows_weight():
    ring = Ring({"a": 1.0, "b": 2.5}, vnodes=10)
    owners = Counter(ring._owners)
    assert owners == {"a": 10, "b": 25}
    # Tiny weights still get one point so the node can own keys.
    assert Counter(Ring({"a": 1.0, "b": 0.01}, vnodes=10)._owners)["b"] == 1


def test_ring_rejects_zero_vnodes(nodes):
    with pytest.raises(ValueError):
        Ring(nodes, vnodes=0)


def test_ring_rebuild_keeps_vnodes(nodes):
    assert Ring(nodes, vnodes=7).with_node("n5").vnodes == 7


@pytest.mark.parametrize("kind", ["ring", "rendezvous"])
def test_preference_lists_are_distinct_and_start_with_owner(kind, nodes, keys):
    s = build(kind, nodes)
    for key in keys[:200]:
        prefs = s.preference(key, 3)
        assert len(set(prefs)) == 3
        assert prefs[0] == s.place(key)
    with pytest.raises(ValueError):
        s.preference("k", 5)


@pytest.mark.parametrize("kind", ["modulo", "jump"])
def test_unweighted_strategies_have_no_preference_list(kind, nodes):
    with pytest.raises(NotImplementedError):
        build(kind, nodes).preference("k", 2)


def test_jump_bucket_only_moves_keys_to_the_new_bucket():
    for h in range(0, 10**6, 7919):
        before, after = jump_bucket(h, 10), jump_bucket(h, 11)
        assert after == before or after == 10


def test_jump_bucket_validates_and_handles_one_bucket():
    assert jump_bucket(12345, 1) == 0
    with pytest.raises(ValueError):
        jump_bucket(1, 0)
