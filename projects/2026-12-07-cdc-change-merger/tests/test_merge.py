import pytest

from cdcmerge.events import ChangeEvent
from cdcmerge.merge import Row, Snapshot, compact_tombstones, merge


def ev(lsn, op, id_, line=0, before=None, **after):
    key = (str(id_),)
    image = None if op == "d" else {"id": id_, **after}
    return ChangeEvent(lsn=lsn, op=op, key=key, before=before, after=image,
                       line=line or lsn, key_values={"id": id_})


def snap(**rows):
    return Snapshot({(k,): r for k, r in rows.items()})


def test_applies_in_lsn_order_not_arrival_order():
    events = [ev(3, "u", 1, name="third"), ev(1, "c", 1, name="first"),
              ev(2, "u", 1, name="second")]
    result = merge(Snapshot(), events)
    assert result.snapshot.rows[("1",)].values["name"] == "third"
    assert result.snapshot.rows[("1",)].lsn == 3
    assert result.changed == {("1",): "insert"}


def test_stale_events_are_skipped_and_replay_is_idempotent():
    base = snap(**{"1": Row({"id": "1", "name": "a"}, lsn=10)})
    events = [ev(9, "u", 1, name="old"), ev(10, "u", 1, name="same")]
    result = merge(base, events)
    assert result.stats["stale"] == 2
    assert result.snapshot.rows == base.rows
    assert result.changed == {}


def test_tombstone_blocks_late_resurrection():
    base = snap(**{"1": Row({"id": "1"}, lsn=5)})
    first = merge(base, [ev(8, "d", 1)])
    assert first.changed == {("1",): "delete"}
    late = merge(first.snapshot, [ev(7, "u", 1, name="late")])
    assert late.stats["stale"] == 1
    assert ("1",) not in late.snapshot.live()


def test_duplicate_vs_conflicting_duplicate():
    events = [ev(1, "c", 1, line=1, name="a"), ev(1, "c", 1, line=2, name="a"),
              ev(2, "c", 2, line=3, name="b"), ev(2, "c", 2, line=4, name="B")]
    result = merge(Snapshot(), events)
    assert result.stats["duplicate"] == 1
    assert result.stats["conflict"] == 1
    assert result.snapshot.rows[("2",)].values["name"] == "b"  # first line wins
    assert [a.kind for a in result.anomalies] == ["conflicting_duplicate"]


@pytest.mark.parametrize("mode, applied", [("lenient", True), ("strict", False)])
def test_update_on_missing_depends_on_mode(mode, applied):
    result = merge(Snapshot(), [ev(1, "u", 1, name="x")], mode=mode)
    assert result.anomalies[0].kind == "update_on_missing"
    assert result.anomalies[0].applied is applied
    assert (("1",) in result.snapshot.live()) is applied


def test_create_on_existing_and_delete_on_missing():
    base = snap(**{"1": Row({"id": "1"}, lsn=1)})
    result = merge(base, [ev(2, "c", 1, name="dup"), ev(3, "d", 9)])
    kinds = [a.kind for a in result.anomalies]
    assert kinds == ["create_on_existing", "delete_on_missing"]
    tomb = result.snapshot.rows[("9",)]
    assert tomb.deleted and tomb.values == {"id": 9}  # key columns survive


def test_before_image_mismatch_is_flagged_by_column():
    base = snap(**{"1": Row({"id": "1", "tier": "silver", "city": "Oslo"}, lsn=1)})
    result = merge(base, [ev(2, "u", 1, before={"tier": "gold", "city": "Oslo"},
                             tier="platinum", city="Oslo")], mode="strict")
    assert result.anomalies[0].kind == "before_image_mismatch"
    assert result.anomalies[0].detail == "columns differ: tier"
    assert result.snapshot.rows[("1",)].values["tier"] == "silver"


def test_partial_updates_keep_missing_columns():
    base = snap(**{"1": Row({"id": "1", "name": "a", "city": "Oslo"}, lsn=1)})
    full = merge(base, [ev(2, "u", 1, city="Rome")])
    part = merge(base, [ev(2, "u", 1, city="Rome")], partial_updates=True)
    assert "name" not in full.snapshot.rows[("1",)].values
    assert part.snapshot.rows[("1",)].values == {"id": 1, "name": "a", "city": "Rome"}


def test_insert_then_delete_in_same_batch_has_no_net_change():
    result = merge(Snapshot(), [ev(1, "c", 1), ev(2, "d", 1)])
    assert result.changed == {}
    assert result.snapshot.rows[("1",)].deleted


def test_input_snapshot_is_not_mutated_and_mode_is_validated():
    base = snap(**{"1": Row({"id": "1"}, lsn=1)})
    merge(base, [ev(2, "d", 1)])
    assert not base.rows[("1",)].deleted
    with pytest.raises(ValueError):
        merge(base, [], mode="yolo")


def test_compact_tombstones_respects_retention():
    s = snap(**{"1": Row({"id": "1"}, lsn=10, deleted=True),
                "2": Row({"id": "2"}, lsn=95, deleted=True),
                "3": Row({"id": "3"}, lsn=100)})
    kept, removed = compact_tombstones(s, retain_lsns=10)
    assert removed == 1 and set(kept.rows) == {("2",), ("3",)}
    with pytest.raises(ValueError):
        compact_tombstones(s, -1)
