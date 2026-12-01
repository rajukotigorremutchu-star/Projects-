"""Outbox relay: PostgreSQL events table -> append-only JSONL segments for Spark.

Why not just `WHERE seq > last_seq`? Identity values are assigned when a row is
inserted, not when its transaction commits, so a slow transaction can commit
seq 100 after seq 101 was already exported, and a seq-only cursor would skip it
for ever. Each row records the id of the transaction that wrote it (txid), and
the relay only reads rows whose txid is older than the oldest transaction still
running (pg_snapshot_xmin). Every such transaction has finished, so no row can
appear later behind the cursor. The cursor is (txid, seq).

Segments are written to a temp dir, fsynced, then renamed into place, and only
then is the checkpoint advanced. A crash between the rename and the checkpoint
re-exports rows into a differently named segment; the Spark jobs deduplicate on
event_id, so this is at-least-once delivery with exactly-once results.
"""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

import orjson

log = logging.getLogger(__name__)

FETCH_SQL = """
SELECT txid::text AS txid, seq, event_id, tenant_id, event_type, occurred_at, received_at,
       payload::text AS payload
FROM events
WHERE (txid, seq) > ($1::xid8, $2::bigint)
  AND txid < pg_snapshot_xmin(pg_current_snapshot())
ORDER BY txid, seq
LIMIT $3
"""


def _fsync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class SegmentExporter:
    def __init__(self, pool, landing_dir: str | os.PathLike, name: str = "landing", batch_size: int = 20_000):
        self.pool = pool
        self.name = name
        self.batch_size = batch_size
        self.root = Path(landing_dir)
        self.events_dir = self.root / "events"
        self.tmp_dir = self.root / "_tmp"
        self.events_dir.mkdir(parents=True, exist_ok=True)
        self.tmp_dir.mkdir(parents=True, exist_ok=True)

    async def checkpoint(self) -> tuple[int, int, int]:
        row = await self.pool.fetchrow(
            "SELECT last_txid::text AS t, last_seq, exported FROM export_checkpoints WHERE name = $1", self.name)
        if row is None:
            return 0, 0, 0
        return int(row["t"]), row["last_seq"], row["exported"]

    async def export_once(self) -> int:
        """Export one segment. Returns the number of rows written (0 when caught up)."""
        last_txid, last_seq, _ = await self.checkpoint()
        rows = await self.pool.fetch(FETCH_SQL, last_txid, last_seq, self.batch_size)
        if not rows:
            return 0
        first, last = rows[0], rows[-1]
        fname = f"part-{first['txid']}-{first['seq']}-{last['txid']}-{last['seq']}.jsonl"
        tmp = self.tmp_dir / fname
        with open(tmp, "wb") as f:
            for r in rows:
                f.write(orjson.dumps({
                    "event_id": r["event_id"], "tenant_id": r["tenant_id"], "event_type": r["event_type"],
                    "occurred_at": r["occurred_at"], "received_at": r["received_at"], "seq": r["seq"],
                    "payload": orjson.Fragment(r["payload"]),
                }))
                f.write(b"\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.events_dir / fname)
        _fsync_dir(self.events_dir)
        await self.pool.execute(
            """INSERT INTO export_checkpoints (name, last_txid, last_seq, exported) VALUES ($1, $2::xid8, $3, $4)
               ON CONFLICT (name) DO UPDATE SET last_txid = EXCLUDED.last_txid, last_seq = EXCLUDED.last_seq,
                   exported = export_checkpoints.exported + EXCLUDED.exported, updated_at = now()""",
            self.name, int(last["txid"]), last["seq"], len(rows))
        return len(rows)

    async def drain(self) -> int:
        total = 0
        while (n := await self.export_once()):
            total += n
        return total

    async def run(self, poll_seconds: float = 1.0, stop: asyncio.Event | None = None) -> None:
        stop = stop or asyncio.Event()
        while not stop.is_set():
            try:
                n = await self.drain()
                if n:
                    log.info("exported %d events", n)
            except Exception:
                log.exception("export failed; will retry")
            try:
                await asyncio.wait_for(stop.wait(), poll_seconds)
            except asyncio.TimeoutError:
                pass
