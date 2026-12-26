import pytest

from walkv.crash import (bitflip_test, build_log, compaction_crash_test, load_workload,
                         truncation_test)


def test_workload_loads(workload):
    assert len(workload) == 14
    assert sum(len(b) for b in workload) == 18
    log = build_log(workload)
    assert len(log.ends) == 14 and log.ends[-1] == len(log.data)
    assert log.states[-1]["sku:1001"] == "widget|qty=35"
    assert "order:5001" not in log.states[-1]


def test_every_truncation_recovers_committed_prefix(workload):
    s = truncation_test(workload)
    assert s.ok, s.failures
    assert s.cases == len(build_log(workload).data) + 1
    assert s.stops["eof"] == 15  # cut exactly on each record boundary, incl. 0


def test_bitflips_never_yield_a_wrong_state(workload):
    s = bitflip_test(workload, flips=150, seed=3)
    assert s.ok, s.failures
    assert s.stops.get("eof", 0) == 0  # every flip was detected
    assert s.mid_log_reports > 100


def test_compaction_crash_skips_snapshotted_records(workload):
    s = compaction_crash_test(workload)
    assert s.ok, s.failures
    assert s.cases == 15


def test_bad_workload_names_line(tmp_path):
    p = tmp_path / "w.jsonl"
    p.write_text('{"op": "put", "key": "a", "value": "1"}\n{"op": "batch", "ops": []}\n')
    with pytest.raises(ValueError, match=":2:"):
        load_workload(str(p))
