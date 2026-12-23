from datetime import timedelta

import pytest

from freshwatch.catalog import CatalogError, catalog_from_dict, parse_time


def table(name, **kw):
    return {"name": name, "cadence": "daily", "sla_hours": 2, "since": "2026-12-01", **kw}


def test_parse_time_handles_z_and_naive_values():
    assert parse_time("2026-12-23T09:00Z") == parse_time("2026-12-23T09:00:00+00:00")
    assert parse_time("2026-12-23T10:00+01:00") == parse_time("2026-12-23 09:00")


def test_topological_order_puts_upstreams_first():
    cat = catalog_from_dict({"tables": [
        table("c", upstream=["b", "a"]), table("b", upstream=["a"]), table("a"),
    ]})
    assert cat.order.index("a") < cat.order.index("b") < cat.order.index("c")
    assert cat.downstream("a") == ["b", "c"]


def test_cycle_is_reported_with_its_path():
    with pytest.raises(CatalogError, match="cycle: a -> b -> a"):
        catalog_from_dict({"tables": [table("a", upstream=["b"]), table("b", upstream=["a"])]})


@pytest.mark.parametrize("bad, message", [
    (table("a", upstream=["zzz"]), "unknown upstream"),
    (table("a", upstream=["a"]), "itself"),
    (table("a", cadence="weekly"), "cadence"),
    (table("a", sla_hours=-1), "sla_hours"),
    (table("a", since="2026-12-01T05:00"), "not aligned"),
    (table("a", volume={"window": 3, "min_history": 5}), "volume"),
])
def test_invalid_tables_are_rejected(bad, message):
    with pytest.raises(CatalogError, match=message):
        catalog_from_dict({"tables": [bad]})


def test_duplicate_and_empty_catalogs_are_rejected():
    with pytest.raises(CatalogError, match="duplicate"):
        catalog_from_dict({"tables": [table("a"), table("a")]})
    with pytest.raises(CatalogError):
        catalog_from_dict({"tables": []})


def test_due_partitions_respect_window_end_plus_sla():
    spec = catalog_from_dict({"tables": [table("a")]}).tables["a"]
    # 2026-12-02 ends at 12-03 00:00 and is due at 02:00
    assert spec.due_partitions(parse_time("2026-12-03T01:59")) == ["2026-12-01"]
    assert spec.due_partitions(parse_time("2026-12-03T02:00")) == ["2026-12-01", "2026-12-02"]
    hourly = catalog_from_dict({"tables": [
        {"name": "h", "cadence": "hourly", "since": "2026-12-01T00"}]}).tables["h"]
    assert hourly.window("2026-12-01T05")[1] - hourly.window("2026-12-01T05")[0] == timedelta(hours=1)
    assert len(hourly.due_partitions(parse_time("2026-12-01T03:00"))) == 3
