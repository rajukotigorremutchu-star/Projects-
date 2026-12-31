import json

from compactplan.manifest import load_manifest
from compactplan.planner import PlanConfig, build_plan
from compactplan.report import plan_totals, render_text, to_document
from compactplan.staleness import check_plan
from conftest import AS_OF, mk


def sample_plan(data_dir, **cfg):
    return build_plan(load_manifest(str(data_dir / "manifest.csv")), PlanConfig(**cfg), AS_OF)


def test_sample_plan_summary(data_dir):
    plan = sample_plan(data_dir)
    s = to_document(plan)["summary"]
    assert (s["files_before"], s["files_after"], s["jobs"]) == (376, 61, 13)
    status = {d.partition: d.status for d in plan.partitions}
    assert status["dt=2026-12-24"] == "healthy"
    assert status["dt=2026-12-30"] == "hot"
    assert "dt=2026-12-27#0" in render_text(plan)


def test_totals_conserve_bytes_and_count_outputs(data_dir):
    plan = sample_plan(data_dir)
    before, after = plan_totals(plan, False), plan_totals(plan, True)
    assert before.total_bytes == after.total_bytes
    removed = sum(j.files_removed for j in plan.jobs)
    assert before.files - after.files == removed


def test_document_is_json_and_lists_every_input(data_dir):
    plan = sample_plan(data_dir)
    doc = json.loads(json.dumps(to_document(plan)))
    paths = [i["path"] for j in doc["jobs"] for i in j["inputs"]]
    assert len(paths) == len(set(paths)) == sum(len(j.inputs) for j in plan.jobs)


def test_check_flags_missing_and_changed(data_dir):
    doc = to_document(sample_plan(data_dir))
    checks = {c.job_id: c for c in check_plan(doc, load_manifest(str(data_dir / "manifest_later.csv")))}
    stale = sorted(j for j, c in checks.items() if c.stale)
    assert stale == ["dt=2026-12-25#0", "dt=2026-12-27#0"]
    assert checks["dt=2026-12-27#0"].missing == ["events/dt=2026-12-27/part-00007.parquet"]
    assert checks["dt=2026-12-25#0"].changed == ["events/dt=2026-12-25/part-00003.parquet"]
    assert checks["dt=2026-12-28#0"].new_in_partition == ["events/dt=2026-12-28/part-00030.parquet"]
    assert not checks["dt=2026-12-28#0"].stale


def test_check_same_manifest_is_clean(data_dir):
    doc = to_document(sample_plan(data_dir))
    assert not any(c.stale for c in check_plan(doc, load_manifest(str(data_dir / "manifest.csv"))))


def test_mtime_change_alone_is_stale():
    files = [mk("a", "p", 1), mk("b", "p", 1)]
    doc = to_document(build_plan(files, PlanConfig(), AS_OF))
    touched = [mk("a", "p", 1, AS_OF), mk("b", "p", 1)]
    (check,) = check_plan(doc, touched)
    assert check.changed == ["a"]
