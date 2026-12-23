"""Table catalog: cadence, SLA and upstream dependencies.

A catalog is JSON of the form::

    {"tables": [
        {"name": "stg_orders", "cadence": "daily", "sla_hours": 3,
         "since": "2026-12-16", "upstream": ["raw_orders"],
         "volume": {"window": 7, "min_history": 4, "threshold": 4.0}}
    ]}

A partition is the time window ``[start, start + cadence)``. It is *due* once
``start + cadence + sla`` has passed: from then on, not having it is a breach.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

CADENCES = {"hourly": timedelta(hours=1), "daily": timedelta(days=1)}
_KEY_FORMATS = {"hourly": "%Y-%m-%dT%H", "daily": "%Y-%m-%d"}


class CatalogError(ValueError):
    """The catalog is malformed; checks cannot run."""


def parse_time(text: str) -> datetime:
    """Parse an ISO-8601 timestamp or date. Naive values are taken as UTC."""
    text = text.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    value = datetime.fromisoformat(text)
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class TableSpec:
    name: str
    cadence: str
    sla: timedelta
    since: datetime
    upstream: tuple[str, ...] = ()
    volume_window: int = 7
    volume_min_history: int = 4
    volume_threshold: float = 4.0

    @property
    def step(self) -> timedelta:
        return CADENCES[self.cadence]

    def key(self, start: datetime) -> str:
        return start.strftime(_KEY_FORMATS[self.cadence])

    def start_of(self, key: str) -> datetime:
        """Window start of a partition key; raises ValueError if malformed."""
        start = datetime.strptime(key, _KEY_FORMATS[self.cadence])
        return start.replace(tzinfo=timezone.utc)

    def window(self, key: str) -> tuple[datetime, datetime]:
        start = self.start_of(key)
        return start, start + self.step

    def deadline(self, key: str) -> datetime:
        return self.window(key)[1] + self.sla

    def due_partitions(self, as_of: datetime) -> list[str]:
        """Every partition from ``since`` whose deadline is at or before as_of."""
        keys, start = [], self.since
        while start + self.step + self.sla <= as_of:
            keys.append(self.key(start))
            start += self.step
        return keys


@dataclass
class Catalog:
    tables: dict[str, TableSpec]
    order: list[str]  # topological: every table after all of its upstreams

    def downstream(self, name: str) -> list[str]:
        return [t for t in self.order if name in self.tables[t].upstream]


def _spec_from_dict(raw: dict) -> TableSpec:
    name = raw.get("name")
    if not isinstance(name, str) or not name:
        raise CatalogError(f"table entry without a name: {raw!r}")
    cadence = raw.get("cadence")
    if cadence not in CADENCES:
        raise CatalogError(
            f"{name}: cadence must be one of {sorted(CADENCES)}, got {cadence!r}"
        )
    sla_hours = raw.get("sla_hours", 0)
    if not isinstance(sla_hours, (int, float)) or sla_hours < 0:
        raise CatalogError(f"{name}: sla_hours must be a number >= 0")
    if "since" not in raw:
        raise CatalogError(f"{name}: 'since' (first partition) is required")
    try:
        since = parse_time(str(raw["since"]))
    except ValueError as exc:
        raise CatalogError(f"{name}: bad 'since': {exc}") from None
    spec_probe = TableSpec(name, cadence, timedelta(0), since)
    if spec_probe.start_of(spec_probe.key(since)) != since:
        raise CatalogError(f"{name}: 'since' {raw['since']} is not aligned to {cadence}")
    upstream = raw.get("upstream", [])
    if not isinstance(upstream, list) or not all(isinstance(u, str) for u in upstream):
        raise CatalogError(f"{name}: upstream must be a list of table names")
    volume = raw.get("volume", {})
    window = int(volume.get("window", 7))
    min_history = int(volume.get("min_history", 4))
    threshold = float(volume.get("threshold", 4.0))
    if window < 1 or min_history < 1 or min_history > window or threshold <= 0:
        raise CatalogError(
            f"{name}: volume needs window >= min_history >= 1 and threshold > 0"
        )
    return TableSpec(
        name=name,
        cadence=cadence,
        sla=timedelta(hours=sla_hours),
        since=since,
        upstream=tuple(dict.fromkeys(upstream)),
        volume_window=window,
        volume_min_history=min_history,
        volume_threshold=threshold,
    )


def _topological_order(tables: dict[str, TableSpec]) -> list[str]:
    """Depth-first order; raises CatalogError naming the cycle if there is one."""
    order: list[str] = []
    state: dict[str, int] = {}  # 1 = on the stack, 2 = done
    stack: list[str] = []

    def visit(name: str) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            cycle = stack[stack.index(name):] + [name]
            raise CatalogError("dependency cycle: " + " -> ".join(cycle))
        state[name] = 1
        stack.append(name)
        for up in tables[name].upstream:
            visit(up)
        stack.pop()
        state[name] = 2
        order.append(name)

    for name in sorted(tables):
        visit(name)
    return order


def catalog_from_dict(data: dict) -> Catalog:
    entries = data.get("tables") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise CatalogError("catalog needs a non-empty 'tables' list")
    tables: dict[str, TableSpec] = {}
    for raw in entries:
        spec = _spec_from_dict(raw)
        if spec.name in tables:
            raise CatalogError(f"duplicate table {spec.name}")
        tables[spec.name] = spec
    for spec in tables.values():
        for up in spec.upstream:
            if up == spec.name:
                raise CatalogError(f"{spec.name} lists itself as upstream")
            if up not in tables:
                raise CatalogError(f"{spec.name}: unknown upstream table {up}")
    return Catalog(tables=tables, order=_topological_order(tables))


def load_catalog(path: str) -> Catalog:
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except json.JSONDecodeError as exc:
        raise CatalogError(f"{path}: invalid JSON: {exc}") from None
    return catalog_from_dict(data)
