"""Attribute bad partitions to the upstream partitions that caused them.

When an hourly ingestion table misses one hour, the daily staging table built
from it misses that day, and every fact table on top misses it too. Paging
each owner is noise: only the first table in the chain has something to fix.

A *bad* partition is one with an error finding (missing or empty). A bad
partition of table T is *explained* when some upstream U of T has a bad
partition whose time window overlaps it. Explanations chain, so each bad
partition traces back to one or more *root* partitions that nothing upstream
explains. Tables are then classified:

* ``failing``: has at least one unexplained (root) bad partition
* ``blocked``: every bad partition is explained by upstream problems
* ``warn``:    no errors, only warnings
* ``ok``:      no findings
"""

from __future__ import annotations

from dataclasses import dataclass, field

from freshwatch.catalog import Catalog
from freshwatch.checks import ERROR, TableResult

Ref = tuple[str, str]  # (table, partition)


@dataclass
class Attribution:
    table: str
    status: str
    # bad partition -> upstream bad partitions that overlap it (empty = root)
    causes: dict[str, list[Ref]] = field(default_factory=dict)
    # bad partition -> root partitions it traces back to
    roots: dict[str, list[Ref]] = field(default_factory=dict)

    @property
    def root_tables(self) -> list[str]:
        return sorted({t for refs in self.roots.values() for t, _ in refs})


def _overlaps(a: tuple, b: tuple) -> bool:
    return a[0] < b[1] and b[0] < a[1]


def attribute(catalog: Catalog, results: dict[str, TableResult]) -> dict[str, Attribution]:
    bad: dict[str, list[str]] = {
        name: sorted(
            {f.partition for f in res.findings if f.severity == ERROR},
            key=catalog.tables[name].start_of,
        )
        for name, res in results.items()
    }
    roots: dict[Ref, list[Ref]] = {}
    out: dict[str, Attribution] = {}

    for name in catalog.order:  # upstreams are always attributed first
        spec = catalog.tables[name]
        att = Attribution(name, "ok")
        for part in bad.get(name, []):
            window = spec.window(part)
            causes: list[Ref] = []
            for up in spec.upstream:
                up_spec = catalog.tables[up]
                causes += [
                    (up, q) for q in bad.get(up, []) if _overlaps(window, up_spec.window(q))
                ]
            att.causes[part] = causes
            if causes:
                traced = {r for c in causes for r in roots[c]}
                roots[(name, part)] = sorted(traced)
            else:
                roots[(name, part)] = [(name, part)]
            att.roots[part] = roots[(name, part)]

        if any(not c for c in att.causes.values()):
            att.status = "failing"
        elif att.causes:
            att.status = "blocked"
        elif results[name].findings:
            att.status = "warn"
        out[name] = att
    return out


def root_problems(attributions: dict[str, Attribution]) -> list[Ref]:
    """Every root bad partition, once, in catalog order."""
    seen: list[Ref] = []
    for att in attributions.values():
        for part, causes in att.causes.items():
            if not causes:
                seen.append((att.table, part))
    return seen


def impact(attributions: dict[str, Attribution]) -> dict[Ref, list[Ref]]:
    """Root partition -> downstream bad partitions it explains (blast radius)."""
    blast: dict[Ref, list[Ref]] = {r: [] for r in root_problems(attributions)}
    for att in attributions.values():
        for part, refs in att.roots.items():
            for ref in refs:
                if ref != (att.table, part):
                    blast[ref].append((att.table, part))
    return blast
