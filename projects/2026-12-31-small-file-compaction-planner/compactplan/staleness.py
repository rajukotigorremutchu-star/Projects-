"""Check a saved plan against a newer manifest before running it.

A compaction job deletes its inputs after writing the output. If an input was
removed, rewritten or replaced since the plan was made (a concurrent writer,
a retention job, another compaction), running the job would either fail or
silently drop the new data. So each job is re-checked input by input:

- ``missing``: an input path is no longer in the manifest.
- ``changed``: an input's size or modification time differs from the plan.

A job with any missing or changed input is *stale* and must be re-planned.
Files written to a job's partition after the plan that the plan does not
rewrite (new files, or rewrites of files outside the selected jobs) do not
make it stale, but they are reported because the partition may be hot again.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from compactplan.manifest import FileEntry, ManifestError, parse_time


@dataclass
class JobCheck:
    job_id: str
    partition: str
    missing: list[str] = field(default_factory=list)
    changed: list[str] = field(default_factory=list)
    new_in_partition: list[str] = field(default_factory=list)

    @property
    def stale(self) -> bool:
        return bool(self.missing or self.changed)


def check_plan(doc: dict, current: list[FileEntry]) -> list[JobCheck]:
    try:
        jobs = doc["jobs"]
        planned_paths = {i["path"] for job in jobs for i in job["inputs"]}
        planned_partitions = {job["partition"] for job in jobs}
    except (KeyError, TypeError):
        raise ManifestError("plan document is missing jobs/inputs") from None
    now = {f.path: f for f in current}
    as_of = parse_time(doc.get("as_of", "1970-01-01T00:00:00+00:00"))
    fresh: dict[str, list[str]] = {}
    for entry in current:
        if entry.partition in planned_partitions and entry.path not in planned_paths and entry.modified_at > as_of:
            fresh.setdefault(entry.partition, []).append(entry.path)

    results = []
    for job in jobs:
        check = JobCheck(job["id"], job["partition"], new_in_partition=sorted(fresh.get(job["partition"], [])))
        for item in job["inputs"]:
            entry = now.get(item["path"])
            if entry is None:
                check.missing.append(item["path"])
            elif (entry.size_bytes != item["size_bytes"]
                  or entry.modified_at != parse_time(item["modified_at"])):
                check.changed.append(item["path"])
        results.append(check)
    return results


def render_checks(checks: list[JobCheck]) -> str:
    stale = sum(1 for c in checks if c.stale)
    lines = [f"compactplan check: {len(checks)} job(s), {stale} stale"]
    for c in checks:
        lines.append(f"  {c.job_id:<18} {'STALE' if c.stale else 'ok'}")
        for path in c.missing:
            lines.append(f"      missing  {path}")
        for path in c.changed:
            lines.append(f"      changed  {path}")
        if c.new_in_partition:
            lines.append(f"      note: {len(c.new_in_partition)} file(s) written to partition since plan, outside this job")
    return "\n".join(lines)
