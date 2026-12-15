import pytest

from winagg.windows import Window, hopping, tumbling


def test_tumbling_assigns_exactly_one_half_open_window():
    w = tumbling(60)
    assert w.assign(0) == [Window(0, 60)]
    assert w.assign(59) == [Window(0, 60)]
    assert w.assign(60) == [Window(60, 120)]


def test_tumbling_handles_negative_times():
    assert tumbling(60).assign(-1) == [Window(-60, 0)]


def test_hopping_assigns_every_overlapping_window_oldest_first():
    assert hopping(60, 20).assign(65) == [Window(20, 80), Window(40, 100), Window(60, 120)]


def test_hopping_with_uneven_slide():
    windows = hopping(50, 20).assign(45)
    assert windows == [Window(0, 50), Window(20, 70), Window(40, 90)]
    assert all(w.contains(45) for w in windows)


def test_offset_shifts_alignment():
    assert tumbling(60, offset=15).assign(70) == [Window(15, 75)]


@pytest.mark.parametrize("size,slide", [(0, 0), (60, 0), (60, 90), (-5, 5)])
def test_invalid_window_specs_rejected(size, slide):
    with pytest.raises(ValueError):
        hopping(size, slide)


def test_describe():
    assert tumbling(300).describe() == "tumbling 300s"
    assert hopping(300, 60).describe() == "hopping 300s every 60s"
