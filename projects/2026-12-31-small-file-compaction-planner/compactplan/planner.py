"""Bin-packing of small files into compaction jobs, with cooldown and budget.

For each partition:

1. Files smaller than ``small_fraction * target_bytes`` are *small*; larger
   files are left alone (rewriting a 120 MiB file to reach 128 MiB costs more
   than it saves).
2. Small files are packed first-fit decreasing into bins of at most
   ``target_bytes``. Each bin becomes one output file.
3. A bin with fewer than ``min_input_files`` files is dropped: rewriting one
   file into one file removes nothing.
4. A partition with any file modified within ``cooldown`` of ``as_of`` is
   *hot* (probably still being written) and gets no jobs.

Jobs from all partitions are then ranked by files removed per MiB rewritten
and taken greedily until ``max_rewrite_bytes`` would be exceeded. Ties break
on partition name and bin order, so the plan is deterministic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from compactplan.manifest import FileEntry, by_partition

MIB = 1024 * 1024


@dataclass(frozen=True)
class PlanConfig:
    target_bytes: int = 128 * MIB
    small_fraction: float = 0.75
    min_input_files: int = 2
    cooldown: timedelta = timedelta(hours=1)
    max_rewrite_bytes: int | None = None

    def __post_init__(self):
        if self.target_bytes <= 0:
            raise ValueError("target_bytes must be positive")
        if not 0 < self.small_fraction <= 1:
            raise ValueError("small_fraction must be in (0, 1]")
        if self.min_input_files < 2:
            raise ValueError("min_input_files must be at least 2")
        if self.max_rewrite_bytes is not None and self.max_rewrite_bytes < 0:
            raise ValueError("max_rewrite_bytes must not be negative")

    @property
    def small_limit(self) -> int:
        return int(self.target_bytes * self.small_fraction)


@dataclass
class Job:
    partition: str
    index: int
    inputs: list[FileEntry]

    @property
    def input_bytes(self) -> int:
        return sum(f.size_bytes for f in self.inputs)

    @property
    def files_removed(self) -> int:
        return len(self.inputs) - 1

    @property
    def score(self) -> float:
        """Files removed per MiB rewritten (empty files count as 1 byte)."""
        return self.files_removed / max(self.input_bytes, 1) * MIB

    @property
    def job_id(self) -> str:
        return f"{self.partition}#{self.index}"


@dataclass
class PartitionDecision:
    partition: str
    files: list[FileEntry]
    status: str  # "planned", "hot", "healthy", "budget", "partial"
    reason: str
    selected: list[Job] = field(default_factory=list)
    deferred: list[Job] = field(default_factory=list)


@dataclass
class Plan:
    config: PlanConfig
    as_of: datetime
    partitions: list[PartitionDecision]

    @property
    def jobs(self) -> list[Job]:
        return [job for p in self.partitions for job in p.selected]

    @property
    def deferred(self) -> list[Job]:
        return [job for p in self.partitions for job in p.deferred]


def pack_bins(files: list[FileEntry], capacity: int) -> list[list[FileEntry]]:
    """First-fit decreasing; ties on size are broken by path for determinism."""
    bins: list[list[FileEntry]] = []
    loads: list[int] = []
    for entry in sorted(files, key=lambda f: (-f.size_bytes, f.path)):
        for i, load in enumerate(loads):
            if load + entry.size_bytes <= capacity:
                bins[i].append(entry)
                loads[i] += entry.size_bytes
                break
        else:
            bins.append([entry])
            loads.append(entry.size_bytes)
    return bins


def candidate_jobs(partition: str, files: list[FileEntry], config: PlanConfig) -> list[Job]:
    small = [f for f in files if f.size_bytes < config.small_limit]
    bins = pack_bins(small, config.target_bytes)
    kept = [b for b in bins if len(b) >= config.min_input_files]
    return [Job(partition, i, b) for i, b in enumerate(kept)]


def build_plan(entries: list[FileEntry], config: PlanConfig, as_of: datetime) -> Plan:
    decisions: list[PartitionDecision] = []
    candidates: list[Job] = []
    by_name: dict[str, PartitionDecision] = {}
    for name, files in by_partition(entries).items():
        newest = max(f.modified_at for f in files)
        if as_of - newest < config.cooldown:
            age_min = (as_of - newest).total_seconds() / 60
            decision = PartitionDecision(
                name, files, "hot", f"last write {age_min:.0f} min ago, inside cooldown"
            )
        else:
            jobs = candidate_jobs(name, files, config)
            if jobs:
                decision = PartitionDecision(name, files, "planned", "")
                candidates.extend(jobs)
            else:
                small = sum(1 for f in files if f.size_bytes < config.small_limit)
                decision = PartitionDecision(
                    name, files, "healthy",
                    f"{small} small file(s), no bin with {config.min_input_files}+ inputs",
                )
        decisions.append(decision)
        by_name[name] = decision

    candidates.sort(key=lambda j: (-j.score, j.partition, j.index))
    spent = 0
    for job in candidates:
        fits = config.max_rewrite_bytes is None or spent + job.input_bytes <= config.max_rewrite_bytes
        target = by_name[job.partition]
        if fits:
            spent += job.input_bytes
            target.selected.append(job)
        else:
            target.deferred.append(job)

    for decision in decisions:
        if decision.status != "planned":
            continue
        decision.selected.sort(key=lambda j: j.index)
        decision.deferred.sort(key=lambda j: j.index)
        if not decision.selected:
            decision.status, decision.reason = "budget", "all jobs deferred by rewrite budget"
        elif decision.deferred:
            decision.status = "partial"
            decision.reason = f"{len(decision.deferred)} job(s) deferred by rewrite budget"
    return Plan(config, as_of, decisions)
