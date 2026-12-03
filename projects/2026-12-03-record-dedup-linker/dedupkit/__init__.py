"""dedupkit: deduplicate tabular records with blocking, fuzzy matching and clustering.

Standard library only. Pipeline:

    normalize -> block -> score candidate pairs -> cluster (union-find) -> golden records
"""

__version__ = "0.1.0"
