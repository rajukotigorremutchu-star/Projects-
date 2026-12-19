"""sketchprof: profile large CSV columns with small, mergeable sketches.

HyperLogLog for distinct counts, Count-Min with a candidate list for heavy
hitters and a KLL sketch for quantiles. Profiles built on separate partitions
can be merged without re-reading the data.
"""

__version__ = "0.1.0"
