"""Before/after statistics, JSON plan document and text rendering.

The "after" numbers assume each job writes one file whose size is the sum of
its inputs. Real engines re-encode and recompress, so the true size differs;
the file counts are exact, the byte figures are estimates.
"""

from __future__ import annotations

from dataclasses import dataclass

from compactplan.planner import MIB, Plan

PLAN_VERSION = 1


@dataclass
class Totals:
    files: int
    small_files: int
    total_bytes: int

    @property
    def small_ratio(self) -> float:
        return self.small_files / self.files if self.files else 0.0

    @property
    def mean_mib(self) -> float:
        return self.total_bytes / self.files / MIB if self.files else 0.0


def partition_totals(decision, small_limit: int, after: bool) -> Totals:
    files = decision.files
    total = sum(f.size_bytes for f in files)
    if not after:
        small = sum(1 for f in files if f.size_bytes < small_limit)
        return Totals(len(files), small, total)
    rewritten = {f.path for job in decision.selected for f in job.inputs}
    kept = [f for f in files if f.path not in rewritten]
    outputs = [job.input_bytes for job in decision.selected]
    small = sum(1 for f in kept if f.size_bytes < small_limit)
    small += sum(1 for size in outputs if size < small_limit)
    return Totals(len(kept) + len(outputs), small, total)


def plan_totals(plan: Plan, after: bool) -> Totals:
    limit = plan.config.small_limit
    parts = [partition_totals(d, limit, after) for d in plan.partitions]
    return Totals(
        sum(p.files for p in parts),
        sum(p.small_files for p in parts),
        sum(p.total_bytes for p in parts),
    )


def to_document(plan: Plan) -> dict:
    """The JSON plan: config, jobs with their exact inputs, and the summary."""
    cfg = plan.config
    before, after = plan_totals(plan, False), plan_totals(plan, True)
    rewrite = sum(job.input_bytes for job in plan.jobs)
    return {
        "version": PLAN_VERSION,
        "as_of": plan.as_of.isoformat(),
        "config": {
            "target_bytes": cfg.target_bytes,
            "small_fraction": cfg.small_fraction,
            "min_input_files": cfg.min_input_files,
            "cooldown_seconds": int(cfg.cooldown.total_seconds()),
            "max_rewrite_bytes": cfg.max_rewrite_bytes,
        },
        "summary": {
            "files_before": before.files,
            "files_after": after.files,
            "small_ratio_before": round(before.small_ratio, 4),
            "small_ratio_after": round(after.small_ratio, 4),
            "bytes_rewritten": rewrite,
            "write_amplification": round(rewrite / before.total_bytes, 4) if before.total_bytes else 0.0,
            "jobs": len(plan.jobs),
            "jobs_deferred": len(plan.deferred),
        },
        "partitions": [
            {
                "partition": d.partition,
                "status": d.status,
                "reason": d.reason,
                "files_before": partition_totals(d, cfg.small_limit, False).files,
                "files_after": partition_totals(d, cfg.small_limit, True).files,
            }
            for d in plan.partitions
        ],
        "jobs": [
            {
                "id": job.job_id,
                "partition": job.partition,
                "output_bytes_estimate": job.input_bytes,
                "inputs": [
                    {"path": f.path, "size_bytes": f.size_bytes, "modified_at": f.modified_at.isoformat()}
                    for f in job.inputs
                ],
            }
            for job in plan.jobs
        ],
    }


def _mib(n: int) -> str:
    return f"{n / MIB:.1f} MiB"


def render_text(plan: Plan) -> str:
    doc = to_document(plan)
    s = doc["summary"]
    cfg = plan.config
    lines = [
        f"compactplan: as of {plan.as_of.isoformat()}, target {_mib(cfg.target_bytes)}, "
        f"small < {_mib(cfg.small_limit)}",
        "",
        f"{'partition':<16} {'files':>6} {'after':>6} {'small':>6}  status",
    ]
    for d in plan.partitions:
        b = partition_totals(d, cfg.small_limit, False)
        a = partition_totals(d, cfg.small_limit, True)
        status = d.status + (f" ({d.reason})" if d.reason else "")
        lines.append(f"{d.partition:<16} {b.files:>6} {a.files:>6} {b.small_files:>6}  {status}")
    lines += [
        "",
        f"files {s['files_before']} -> {s['files_after']}; small-file ratio "
        f"{s['small_ratio_before']:.1%} -> {s['small_ratio_after']:.1%}",
        f"rewrite {_mib(s['bytes_rewritten'])} in {s['jobs']} job(s) "
        f"(write amplification {s['write_amplification']:.1%}); {s['jobs_deferred']} deferred",
    ]
    if plan.jobs:
        lines.append("jobs:")
        for job in plan.jobs:
            lines.append(
                f"  {job.job_id:<18} {len(job.inputs):>3} files -> 1 ({_mib(job.input_bytes)})"
            )
    return "\n".join(lines)
