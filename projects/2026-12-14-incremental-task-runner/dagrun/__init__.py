"""dagrun: a small incremental task-graph runner.

Tasks declare dependencies, input files and output files. dagrun validates the
graph, orders it, computes parallel levels and the critical path, and decides
which tasks are stale by fingerprinting definitions, inputs and upstream
results, so a rerun only does the work that changed.
"""

__version__ = "0.1.0"
