import random
from datetime import timedelta

import pytest

from compactplan.planner import MIB, PlanConfig, build_plan, pack_bins
from conftest import AS_OF, mk


def test_pack_bins_respects_capacity_keeps_every_file_and_leaves_no_mergeable_bins():
    rng = random.Random(7)
    files = [mk(f"f{i}", "p", rng.uniform(0.1, 90)) for i in range(300)]
    bins = pack_bins(files, 128 * MIB)
    assert sorted(f.path for b in bins for f in b) == sorted(f.path for f in files)
    assert all(sum(f.size_bytes for f in b) <= 128 * MIB for b in bins)
    # first fit never leaves two bins whose contents would fit together,
    # so at most one bin is half full or less
    loads = [sum(f.size_bytes for f in b) for b in bins]
    assert sum(1 for load in loads if load <= 64 * MIB) <= 1
    assert all(a + b > 128 * MIB for i, a in enumerate(loads) for b in loads[i + 1:])


def test_pack_bins_is_deterministic_on_ties():
    files = [mk(name, "p", 10) for name in "dcba"]
    assert [[f.path for f in b] for b in pack_bins(files, 20 * MIB)] == [["a", "b"], ["c", "d"]]


def test_large_files_are_left_alone_and_single_file_bins_dropped():
    files = [mk("big1", "p", 120), mk("big2", "p", 100), mk("s1", "p", 90), mk("s2", "p", 50)]
    plan = build_plan(files, PlanConfig(), AS_OF)
    # 90 + 50 > 128, so each small file would sit alone: nothing to do
    assert plan.jobs == []
    assert plan.partitions[0].status == "healthy"


def test_basic_job():
    files = [mk(f"s{i}", "p", 10) for i in range(5)] + [mk("big", "p", 127)]
    plan = build_plan(files, PlanConfig(), AS_OF)
    (job,) = plan.jobs
    assert job.files_removed == 4 and job.input_bytes == 50 * MIB
    assert "big" not in {f.path for f in job.inputs}


def test_hot_partition_is_skipped():
    files = [mk("a", "hot", 1, AS_OF - timedelta(minutes=5)), mk("b", "hot", 1)]
    files += [mk("c", "cold", 1), mk("d", "cold", 1)]
    plan = build_plan(files, PlanConfig(cooldown=timedelta(minutes=30)), AS_OF)
    status = {d.partition: d.status for d in plan.partitions}
    assert status == {"cold": "planned", "hot": "hot"}
    assert [j.partition for j in plan.jobs] == ["cold"]


def test_budget_takes_best_ratio_first():
    files = [mk(f"tiny{i}", "a", 0.5) for i in range(20)]   # 19 removed for 10 MiB
    files += [mk(f"mid{i}", "b", 30) for i in range(4)]     # 3 removed for 120 MiB
    plan = build_plan(files, PlanConfig(max_rewrite_bytes=100 * MIB), AS_OF)
    assert [j.partition for j in plan.jobs] == ["a"]
    assert {d.partition: d.status for d in plan.partitions} == {"a": "planned", "b": "budget"}
    assert sum(j.input_bytes for j in plan.jobs) <= 100 * MIB


def test_zero_budget_plans_nothing():
    files = [mk(f"t{i}", "a", 1) for i in range(5)]
    plan = build_plan(files, PlanConfig(max_rewrite_bytes=0), AS_OF)
    assert plan.jobs == [] and len(plan.deferred) == 1


@pytest.mark.parametrize("kwargs", [
    {"target_bytes": 0}, {"small_fraction": 0}, {"small_fraction": 1.5},
    {"min_input_files": 1}, {"max_rewrite_bytes": -1},
])
def test_config_validation(kwargs):
    with pytest.raises(ValueError):
        PlanConfig(**kwargs)
