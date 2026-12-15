import pytest

from winagg.engine import Event, WindowAggregator
from winagg.windows import Window, hopping, tumbling


def ev(ts, value=1.0, key="k"):
    return Event(ts, key, value)


def test_window_fires_once_watermark_passes_end():
    agg = WindowAggregator(tumbling(60), max_delay=10)
    assert agg.process(ev(5)) == []
    assert agg.process(ev(69)) == []  # watermark 59 < 60
    out = agg.process(ev(70))  # watermark 60
    assert [(e.window, e.kind, e.trigger, e.count) for e in out] == [
        (Window(0, 60), "on_time", "watermark", 1)]


def test_out_of_order_within_max_delay_is_on_time():
    agg = WindowAggregator(tumbling(60), max_delay=30)
    agg.process(ev(50, 1))
    agg.process(ev(80, 2))  # watermark 50
    agg.process(ev(10, 4))  # still before watermark passes 60
    out = agg.process(ev(95, 8))
    assert out[0].kind == "on_time" and out[0].count == 2 and out[0].sum == 5


def test_late_event_within_lateness_emits_update_with_corrected_totals():
    agg = WindowAggregator(tumbling(60), allowed_lateness=30)
    agg.process(ev(10, 2))
    fired = agg.process(ev(60, 0))
    assert fired[0].kind == "on_time" and fired[0].sum == 2
    out = agg.process(ev(20, 5))
    assert len(out) == 1
    update = out[0]
    assert (update.kind, update.trigger, update.count, update.sum, update.min, update.max) == (
        "late_update", "late_event", 2, 7, 2, 5)
    assert agg.stats.late_updates == 1 and agg.stats.on_time == 1


def test_event_after_lateness_goes_to_dropped_side_output():
    agg = WindowAggregator(tumbling(60), allowed_lateness=30)
    agg.process(ev(10))
    agg.process(ev(90))  # watermark 90 = end + lateness -> state purged
    assert agg.open_windows == 1
    assert agg.process(ev(20)) == []
    assert agg.stats.dropped == 1
    dropped = agg.dropped[0]
    assert dropped.window == Window(0, 60) and dropped.watermark == 90


def test_zero_lateness_drops_anything_behind_watermark():
    agg = WindowAggregator(tumbling(60))
    agg.process(ev(61))
    agg.process(ev(59))
    assert agg.stats.dropped == 1


def test_keys_are_aggregated_separately_and_ordered_deterministically():
    agg = WindowAggregator(tumbling(60))
    for key, value in [("b", 1), ("a", 2), ("b", 3)]:
        agg.process(ev(10, value, key))
    out = agg.flush()
    assert [(e.key, e.count, e.sum) for e in out] == [("a", 1, 2), ("b", 2, 4)]
    assert all(e.trigger == "end_of_input" for e in out)


def test_hopping_event_counts_in_every_window():
    agg = WindowAggregator(hopping(60, 30))
    out = agg.run([ev(40, 3)])
    assert [(e.window, e.sum) for e in out] == [(Window(0, 60), 3), (Window(30, 90), 3)]


def test_watermark_never_moves_backwards():
    agg = WindowAggregator(tumbling(60), max_delay=5)
    agg.process(ev(100))
    agg.process(ev(10))  # dropped, but must not lower the watermark
    assert agg.watermark == 95
    assert agg.advance_watermark(50) == []
    assert agg.watermark == 95


def test_flush_then_late_event_is_dropped():
    agg = WindowAggregator(tumbling(60), allowed_lateness=3600)
    agg.run([ev(10)])
    agg.process(ev(20))
    assert agg.stats.dropped == 1 and agg.open_windows == 0


def test_mean_and_dict_output():
    agg = WindowAggregator(tumbling(60))
    out = agg.run([ev(1, 1), ev(2, 2)])
    row = out[0].to_dict()
    assert row["mean"] == 1.5 and row["watermark"] is None
    assert row["window_start"] == 0 and row["window_end"] == 60


def test_state_is_bounded_by_lateness():
    agg = WindowAggregator(tumbling(10), allowed_lateness=20)
    for ts in range(0, 1000, 5):
        agg.process(ev(ts))
    assert agg.open_windows <= 4


def test_negative_settings_rejected():
    with pytest.raises(ValueError):
        WindowAggregator(tumbling(60), max_delay=-1)
