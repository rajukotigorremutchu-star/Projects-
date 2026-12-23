import json
from pathlib import Path

from freshwatch.catalog import catalog_from_dict, parse_time
from freshwatch.checks import check_all, read_loads
from freshwatch.cli import main
from freshwatch.rootcause import attribute, impact, root_problems

DATA = Path(__file__).resolve().parent.parent / "data"
SAMPLE = ["--catalog", str(DATA / "catalog.json"), "--loads", str(DATA / "loads.csv")]

CHAIN = {"tables": [
    {"name": "raw", "cadence": "hourly", "sla_hours": 1, "since": "2026-12-01T00"},
    {"name": "stg", "cadence": "daily", "sla_hours": 2, "since": "2026-12-01", "upstream": ["raw"]},
    {"name": "fct", "cadence": "daily", "sla_hours": 4, "since": "2026-12-01", "upstream": ["stg"]},
    {"name": "side", "cadence": "daily", "sla_hours": 4, "since": "2026-12-01"},
]}


def chain_rows(skip_raw=(), skip_stg=(), skip_fct=()):
    rows = []
    for d in (1, 2, 3):
        for h in range(24):
            key = f"2026-12-{d:02d}T{h:02d}"
            if key not in skip_raw:
                rows.append(("raw", key, f"2026-12-{d:02d}T{h:02d}:30Z", 100))
        for name, skip in (("stg", skip_stg), ("fct", skip_fct), ("side", ())):
            key = f"2026-12-{d:02d}"
            if d < 3 and key not in skip:
                rows.append((name, key, f"2026-12-{d + 1:02d}T01:00Z", 50))
    return rows


def attribute_rows(rows, write_loads, as_of="2026-12-03T06:00Z"):
    cat = catalog_from_dict(CHAIN)
    results = check_all(cat, read_loads(write_loads(rows), cat), parse_time(as_of))
    return attribute(cat, results)


def test_upstream_gap_blocks_downstream_chain(write_loads):
    rows = chain_rows(skip_raw={"2026-12-02T05"}, skip_stg={"2026-12-02"}, skip_fct={"2026-12-02"})
    att = attribute_rows(rows, write_loads)
    assert att["raw"].status == "failing"
    assert att["stg"].status == "blocked" and att["fct"].status == "blocked"
    assert att["stg"].causes["2026-12-02"] == [("raw", "2026-12-02T05")]
    assert att["fct"].roots["2026-12-02"] == [("raw", "2026-12-02T05")]
    assert att["side"].status == "ok"
    assert root_problems(att) == [("raw", "2026-12-02T05")]
    assert impact(att)[("raw", "2026-12-02T05")] == [("stg", "2026-12-02"), ("fct", "2026-12-02")]


def test_gap_in_a_non_overlapping_window_is_a_root_of_its_own(write_loads):
    # raw is missing a 12-02 hour, but stg is missing 12-01: unrelated
    rows = chain_rows(skip_raw={"2026-12-02T05"}, skip_stg={"2026-12-01"})
    att = attribute_rows(rows, write_loads)
    assert att["stg"].status == "failing"
    assert att["stg"].causes["2026-12-01"] == []
    assert set(root_problems(att)) == {("raw", "2026-12-02T05"), ("stg", "2026-12-01")}


def test_table_with_mixed_explained_and_own_errors_is_failing(write_loads):
    rows = chain_rows(skip_raw={"2026-12-02T05"}, skip_stg={"2026-12-02"},
                      skip_fct={"2026-12-01", "2026-12-02"})
    att = attribute_rows(rows, write_loads)
    assert att["fct"].status == "failing"
    assert att["fct"].root_tables == ["fct", "raw"]


def test_cli_on_sample_data_text_report(capsys):
    code = main(["check", *SAMPLE, "--as-of", "2026-12-23T09:00Z"])
    out = capsys.readouterr().out
    assert code == 1
    assert "2 failing, 2 blocked, 2 warn, 1 ok" in out
    assert ("raw_orders 2026-12-22T05  -> blocks stg_orders 2026-12-22, "
            "fct_revenue 2026-12-22, rpt_daily_kpis 2026-12-22") in out


def test_cli_json_report_matches_scenario(capsys):
    main(["check", *SAMPLE, "--as-of", "2026-12-23T09:00Z", "--json"])
    report = json.loads(capsys.readouterr().out)
    status = {t["table"]: t["status"] for t in report["tables"]}
    assert status == {
        "raw_orders": "failing", "fct_revenue": "failing",
        "stg_orders": "blocked", "rpt_daily_kpis": "blocked",
        "dim_customers": "warn", "raw_payments": "warn", "fx_rates": "ok",
    }
    roots = [(r["table"], r["partition"]) for r in report["root_problems"]]
    assert roots == [("raw_orders", "2026-12-22T05"), ("fct_revenue", "2026-12-19")]
    stg = next(t for t in report["tables"] if t["table"] == "stg_orders")
    assert stg["reloads"] == 1 and stg["root_tables"] == ["raw_orders"]
    assert report["input_problems"] == []


def test_cli_exit_codes(capsys, tmp_path):
    # before the outage only fct_revenue 12-19 is broken; warnings are opt-in failures
    assert main(["check", *SAMPLE, "--as-of", "2026-12-19T12:00Z"]) == 0
    assert main(["check", *SAMPLE, "--as-of", "2026-12-22T06:30Z"]) == 1
    bad = tmp_path / "bad.json"
    bad.write_text('{"tables": [{"name": "a", "cadence": "weekly", "since": "2026-12-01"}]}')
    assert main(["check", "--catalog", str(bad), "--loads", str(DATA / "loads.csv")]) == 2
    assert "cadence" in capsys.readouterr().err


def test_fail_on_warn(capsys, tmp_path, write_loads):
    cat = tmp_path / "catalog.json"
    cat.write_text(json.dumps({"tables": [CHAIN["tables"][3]]}))
    loads = write_loads([("side", "2026-12-01", "2026-12-02T05:00Z", 50)])  # 1h late
    args = ["check", "--catalog", str(cat), "--loads", loads, "--as-of", "2026-12-02T12:00Z"]
    assert main(args) == 0
    assert main(args + ["--fail-on", "warn"]) == 1
