import pytest

from hashring.analysis import balance, movement, replica_overlap
from hashring.strategies import Modulo, Rendezvous, Ring, build


def test_balance_counts_every_key(nodes, keys):
    result = balance(Ring(nodes), keys)
    assert sum(result.counts.values()) == len(keys)
    assert result.min_over_fair <= 1.0 <= result.max_over_fair
    assert result.cv >= 0


def test_balance_uses_weighted_fair_share(keys):
    result = balance(Rendezvous({"a": 1.0, "b": 3.0}), keys)
    assert result.expected == {"a": 1000.0, "b": 3000.0}
    assert result.max_over_fair < 1.1
    unweighted = balance(Rendezvous({"a": 1.0, "b": 3.0}), keys, weighted=False)
    assert unweighted.expected == {"a": 2000.0, "b": 2000.0}


def test_more_vnodes_improve_ring_balance(nodes, keys):
    coarse = balance(Ring(nodes, vnodes=2), keys)
    fine = balance(Ring(nodes, vnodes=200), keys)
    assert fine.max_over_fair < coarse.max_over_fair


def test_balance_rejects_empty_keys(nodes):
    with pytest.raises(ValueError):
        balance(Ring(nodes), [])


def test_identical_placements_move_nothing(nodes, keys):
    m = movement(Ring(nodes), Ring(nodes), keys)
    assert m.moved == 0 and m.flows == {}


@pytest.mark.parametrize("kind", ["ring", "rendezvous", "jump"])
def test_consistent_strategies_only_move_keys_to_a_new_node(kind, nodes, keys):
    before = build(kind, nodes)
    m = movement(before, before.with_node("n5"), keys, weighted=kind != "jump")
    assert {dst for _, dst in m.flows} == {"n5"}
    assert 0.15 < m.moved_fraction < 0.25  # about 1/5 of keys


@pytest.mark.parametrize("kind", ["ring", "rendezvous"])
def test_removal_moves_exactly_the_removed_nodes_keys(kind, nodes, keys):
    before = build(kind, nodes)
    m = movement(before, before.without_node("n2"), keys)
    assert {src for src, _ in m.flows} == {"n2"}
    assert m.moved == m.minimum and m.excess == 0


def test_modulo_reshuffles_most_keys(nodes, keys):
    before = Modulo(nodes)
    m = movement(before, before.with_node("n5"), keys, weighted=False)
    assert m.moved_fraction > 0.7
    assert m.excess > len(keys) // 2


def test_jump_removing_a_middle_node_moves_extra_keys(nodes, keys):
    before = build("jump", nodes)
    last = movement(before, before.without_node("n4"), keys, weighted=False)
    middle = movement(before, before.without_node("n2"), keys, weighted=False)
    assert last.excess == 0
    assert middle.excess > len(keys) // 4


def test_replica_overlap_bounds(nodes, keys):
    ring = Ring(nodes)
    assert replica_overlap(ring, ring, keys[:500], 2) == 1.0
    overlap = replica_overlap(ring, ring.with_node("n5"), keys[:500], 2)
    assert 0.6 < overlap < 1.0
    with pytest.raises(ValueError):
        replica_overlap(ring, ring, [], 2)
