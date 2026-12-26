# walkv — key-value store on a checksummed write-ahead log, with crash recovery and a fault-injection harness

## Problem

Anything that keeps state on disk has to answer one question: what happens
if the process dies halfway through a write? The usual answer is a
write-ahead log, but "we have a WAL" hides the parts that are easy to get
wrong:

* a crash mid-append leaves a partial record at the end of the log, and
  recovery must stop there without treating garbage as data;
* after recovery the partial tail must be cut off, or the next append lands
  after it and becomes unreadable;
* a damaged record in the *middle* of the log looks the same as a torn tail
  to a naive reader, which then silently drops everything after it;
* compaction (snapshot + log reset) has its own crash window where records
  can be applied twice.

`walkv` is a small key-value store built to make those cases explicit, plus
a harness that cuts and corrupts its log at every position and checks what
recovery gives back.

## Architecture

```
walkv/
  record.py  Record = crc32 | length | payload(seq, ops). One record is one
             atomic batch of put/delete ops. scan() reads until the first
             untrusted record and says why it stopped: eof, torn_header,
             torn_payload, zero_fill, bad_length, bad_crc, bad_payload or
             seq_regression. After a stop it searches the remaining bytes for
             CRC-valid records with a higher seq to tell a torn tail apart
             from mid-log corruption.
  store.py   Store(dir, sync="always"|"flush", strict=False):
             put / delete / write_batch, get / items; recovery on open
             (snapshot, then log replay, skip seq <= snapshot seq, truncate
             the untrusted tail); compact() = snapshot to tmp, fsync,
             rename, fsync dir, truncate log. RecoveryReport says what
             happened.
  crash.py   Builds the exact log bytes for a workload and the expected
             state after each record, then runs three fault tests in temp
             dirs: truncate at every byte offset, seeded single-bit flips,
             and a crash between snapshot rename and log truncate.
  cli.py     put/get/del/dump/load, inspect, recover [--strict], compact,
             crashtest.
data/
  workload.jsonl      14 writes (18 ops) for an inventory service: multi-key
                      batches, deletes, a delete of a missing key, UTF-8 and
                      an empty value
  bad_workload.jsonl  has an unknown op, for the error path
```

Record layout (little-endian):

```
crc u32 | len u32 | seq u64 | count u32 | { kind u8 | klen u32 | vlen u32 | key | value } * count
```

The CRC covers the length field as well as the payload, so a flipped bit in
the length is caught instead of making the reader skip to the wrong place.

## Setup

```bash
cd projects/2026-12-26-wal-kv-store
python -m pip install -r requirements.txt   # pytest only; the package is stdlib-only
python -m pytest -q                         # 29 passed
```

## Usage

```bash
python -m walkv put /tmp/kv sku:1 "widget|qty=40"
python -m walkv get /tmp/kv sku:1
python -m walkv load /tmp/kv data/workload.jsonl
python -m walkv inspect /tmp/kv            # read-only scan of the log
python -m walkv compact /tmp/kv
```

Fault injection on the sample workload (762-byte log):

```
$ python -m walkv crashtest data/workload.jsonl
truncate          PASS  763 cases  stops: eof=15, torn_header=98, torn_payload=650
bitflip           PASS  200 cases  stops: bad_crc=189, bad_length=2, torn_payload=9  mid-log reports: 183
compaction-crash  PASS  15 cases  stops: eof=15
```

* **truncate**: for every cut 0..762, recovery returns exactly the state of
  the records that end before the cut, the log is truncated to that record
  boundary, a new write succeeds and is still there after another reopen.
* **bitflip**: 200 seeded single-bit flips. Every one was detected (no
  `eof` stop), and the recovered state was always "all records before the
  damaged one", never a state containing a corrupted value. 183 of them were
  correctly reported as mid-log corruption; the other 17 hit the last record,
  where nothing follows.
* **compaction-crash**: a snapshot at each seq 0..14 next to the full log;
  recovery skips exactly the records the snapshot covers.

Mid-log corruption, lenient vs. strict:

```
$ python -m walkv inspect /tmp/kv        # after flipping a bit at byte 100
@0      seq 1    put sku:1001
@50     seq 2    put sku:1002
2 records, 762 bytes, stop: bad_crc at byte 100 (crc mismatch for 43-byte record)
MID-LOG CORRUPTION: 11 valid record(s) after the damage at offsets [151, 230, ...]

$ python -m walkv recover /tmp/kv --strict
error: ... with 11 valid record(s) after it; refusing to truncate in strict mode
```

Without `--strict` the store opens with the two good records, truncates the
rest and reports `mid_log_corruption: true, records_after_damage: 11`.

Exit codes: 0 ok; 1 for a crashtest failure, a missing key on `get`, or
mid-log corruption on `inspect`/`recover`; 2 for usage or input errors.

## Design decisions

* **One record per batch.** A multi-key write is atomic because it is one
  CRC-checked record: recovery applies all of it or none of it. There is no
  separate commit marker to get out of sync.
* **Stop at the first bad record, then look further.** Replaying past a bad
  record would apply later writes without an earlier one they may depend on,
  so recovery never does that. But it does search for valid records after
  the damage, because that is the difference between "crash during the last
  write" (expected, safe to cut) and "disk corrupted committed data" (data
  loss, which the operator should hear about). `strict=True` turns the
  second case into an error.
* **Truncate on recovery.** Leaving a torn tail in place means the next
  append is written after garbage and is lost on the following recovery.
  The truncation test checks this explicitly by writing after every cut and
  reopening.
* **Sequence numbers in every record.** They let recovery skip records
  already in the snapshot (the compaction crash window) and catch a log
  stitched together out of order (`seq_regression`).
* **A bad snapshot is fatal, a bad log tail is not.** The snapshot is
  written to a temp file, fsynced and renamed, so a partial snapshot should
  never be visible; if its CRC fails something other than a crash happened,
  and guessing would be worse than stopping.
* **The harness builds the log itself.** `build_log` uses the same encoder as
  the store, so expected states are computed independently of the recovery
  code under test.

## Limitations

* The whole state lives in memory and the whole log is read on open; this is
  a teaching-scale store, not a database. There is no index, no range scan
  and no size-based automatic compaction.
* Single process, single writer. There is no file locking, so two processes
  opening the same directory will corrupt it.
* The crash harness simulates crashes by truncating and bit-flipping log
  bytes. It does not model real filesystem behaviour such as reordered
  writes across files, lost directory entries after a power cut, or a disk
  that lies about fsync. Those need tools like a real power-cut rig or
  `dm-log-writes`, which this project does not use.
* `sync="flush"` only flushes to the OS; writes acknowledged in that mode
  can be lost on a power failure (not on a process crash). Durability
  numbers for either mode were not measured.
* CRC32 detects all single-bit errors and most others, but it is not a
  cryptographic hash; deliberate tampering is out of scope.
* The resync search after damage tries a decode at every byte offset after
  the damage. That is fine at this scale but slow for large damaged logs.
* Keys and values are UTF-8 strings; there is no binary value API.
