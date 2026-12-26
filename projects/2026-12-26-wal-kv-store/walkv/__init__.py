"""walkv: a small key-value store backed by a checksummed write-ahead log.

Modules:
    record   binary record format (CRC32 framing) and a log scanner that
             classifies where and why a log stops being readable.
    store    the Store: put/delete/batch, fsync policy, crash recovery and
             snapshot compaction.
    crash    fault injection: replay a workload, cut or corrupt the log at
             every offset and check what recovery gives back.
    cli      command line interface.
"""

__version__ = "0.1.0"
