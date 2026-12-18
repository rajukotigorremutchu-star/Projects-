from hashring.hashing import hash64, unit_interval


def test_hash64_is_stable_across_processes():
    # Pinned value: placement must not change between runs or machines.
    assert hash64("a") == 10746897607693076979


def test_hash64_parts_are_unambiguous():
    assert hash64("a", "bc") != hash64("ab", "c")
    assert hash64(1) == hash64("1")


def test_unit_interval_is_strictly_inside_zero_one():
    for value in (0, 1, (1 << 64) - 1, hash64("x")):
        u = unit_interval(value)
        assert 0.0 < u < 1.0
