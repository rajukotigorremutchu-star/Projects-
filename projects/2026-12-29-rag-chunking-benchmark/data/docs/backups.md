# Backups and restore

This guide covers the nightly backup job for the orders database and how to restore from it. It applies to the primary cluster in both regions.

## Schedule

The backup job starts at 01:30 UTC every night and usually finishes within 40 minutes. It takes a full snapshot on Sundays and incremental snapshots on the other six days. Snapshots are written to the archive bucket with server-side encryption enabled.

## Retention

Daily snapshots are kept for 35 days. Weekly full snapshots are kept for 12 months, and the first full snapshot of each quarter is kept for seven years to meet the audit policy. Deleting a snapshot early requires approval from the data protection officer.

## Restore

A restore always goes to a new cluster, never over the running primary. Follow these steps:

1. Pick the snapshot id from the backup dashboard.
2. Run `restore-cluster --snapshot <id> --target orders-restore` from the ops bastion.
3. Wait for the integrity check, which compares row counts and checksums for every table.
4. Point a read-only replica at the restored cluster and ask the owning team to verify recent orders.

A full restore of a 2 TB snapshot takes about three hours. Incremental restores replay each incremental on top of the last full snapshot, so restoring Saturday's state takes the longest.

## Failures

If the backup job fails twice in a row, the on-call engineer is paged. The most common cause is the archive bucket reaching its quota; raise the quota first and rerun the job with `backup-run --resume`. A failed job never deletes older snapshots.
