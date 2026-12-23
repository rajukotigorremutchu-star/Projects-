from freshwatch.catalog import catalog_from_dict, parse_time
from freshwatch.checks import check_all, read_loads, robust_z

AS_OF = parse_time("2026-12-11T06:00Z")  # daily partitions up to 12-09 are due


def catalog(**volume):
    spec = {"name": "t", "cadence": "daily", "sla_hours": 6, "since": "2026-12-01"}
    if volume:
        spec["volume"] = volume
    return catalog_from_dict({"tables": [spec]})


def daily_rows(days, count=1000, hour=3):
    return [("t", f"2026-12-{d:02d}", f"2026-12-{d + 1:02d}T{hour:02d}:00Z", count) for d in days]


def run(rows, write_loads, cat=None, as_of=AS_OF):
    cat = cat or catalog()
    log = read_loads(write_loads(rows), cat)
    return check_all(cat, log, as_of)["t"], log


def kinds(res):
    return [(f.kind, f.partition) for f in res.findings]


def test_complete_on_time_table_has_no_findings(write_loads):
    res, _ = run(daily_rows(range(1, 11)), write_loads)
    assert res.due == 10 and res.loaded == 10 and res.findings == []
    assert res.latest_partition == "2026-12-10"
    assert res.data_age.total_seconds() == 6 * 3600


def test_missing_partitions_are_errors(write_loads):
    res, _ = run(daily_rows([1, 2, 4, 5, 6, 7, 8]), write_loads)
    assert ("missing", "2026-12-03") in kinds(res)
    assert ("missing", "2026-12-09") in kinds(res)
    assert res.has_errors and res.missing == ["2026-12-03", "2026-12-09", "2026-12-10"]


def test_partition_is_due_exactly_at_its_deadline(write_loads):
    # 12-10 ends at 12-11 00:00 and is due at 06:00
    res, _ = run(daily_rows(range(1, 10)), write_loads, as_of=parse_time("2026-12-11T05:59Z"))
    assert res.findings == []
    res, _ = run(daily_rows(range(1, 10)), write_loads)
    assert kinds(res) == [("missing", "2026-12-10")]


def test_late_uses_first_load_and_reloads_are_counted(write_loads):
    rows = daily_rows(range(1, 11))
    rows.append(("t", "2026-12-04", "2026-12-07T00:00Z", 1010))  # backfill, much later
    rows.append(("t", "2026-12-06", "2026-12-07T08:30Z", 1000))  # first load, late
    rows = [r for r in rows if not (r[1] == "2026-12-06" and r[2].endswith("03:00Z"))]
    res, _ = run(rows, write_loads)
    assert kinds(res) == [("late", "2026-12-06")]
    assert "2h30m" in res.findings[0].detail
    assert res.reloads == 1


def test_empty_latest_load_is_an_error_even_if_earlier_load_had_rows(write_loads):
    rows = daily_rows(range(1, 11))
    rows.append(("t", "2026-12-05", "2026-12-06T04:00Z", 0))
    res, _ = run(rows, write_loads)
    assert kinds(res) == [("empty", "2026-12-05")]


def test_loads_after_as_of_are_ignored(write_loads):
    rows = daily_rows(range(1, 10)) + [("t", "2026-12-10", "2026-12-11T07:00Z", 1000)]
    res, _ = run(rows, write_loads, as_of=parse_time("2026-12-11T06:30Z"))
    assert kinds(res) == [("missing", "2026-12-10")]


def test_volume_drop_on_newest_partition_is_flagged(write_loads):
    rows = [("t", f"2026-12-{d:02d}", f"2026-12-{d + 1:02d}T03:00Z", 1000 + 10 * (d % 3))
            for d in range(1, 10)]
    rows.append(("t", "2026-12-10", "2026-12-11T03:00Z", 400))
    res, _ = run(rows, write_loads)
    assert kinds(res) == [("volume", "2026-12-10")]
    rows[-1] = ("t", "2026-12-10", "2026-12-11T03:00Z", 1015)
    res, _ = run(rows, write_loads)
    assert res.findings == []


def test_volume_needs_min_history(write_loads):
    cat = catalog(window=7, min_history=7)
    rows = daily_rows(range(1, 6)) + [("t", "2026-12-06", "2026-12-07T03:00Z", 5)]
    res, _ = run(rows, write_loads, cat=cat, as_of=parse_time("2026-12-07T07:00Z"))
    assert res.findings == []


def test_robust_z_floors_mad_for_flat_history():
    assert robust_z(1000, [1000] * 5) == 0
    assert abs(robust_z(1010, [1000] * 5)) < 1  # 1% move on a flat series is not extreme
    assert robust_z(500, [1000] * 5) < -30


def test_bad_rows_are_skipped_with_line_numbers(write_loads):
    rows = daily_rows(range(1, 11)) + [
        ("nope", "2026-12-01", "2026-12-02T00:00Z", 1),
        ("t", "12/01/2026", "2026-12-02T00:00Z", 1),
        ("t", "2026-12-01", "yesterday", 1),
        ("t", "2026-12-01", "2026-12-02T00:00Z", -4),
    ]
    res, log = run(rows, write_loads)
    assert res.findings == []
    assert len(log.problems) == 4
    assert log.problems[0].startswith("line 12: unknown table")
