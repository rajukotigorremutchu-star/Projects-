"""cdcmerge: apply change-data-capture (CDC) event logs to table snapshots.

Standard library only. Pipeline:

    parse JSONL events -> order by log sequence number (LSN) -> per-key merge
    with stale/duplicate detection and tombstones -> new snapshot + report
"""

__version__ = "0.1.0"
