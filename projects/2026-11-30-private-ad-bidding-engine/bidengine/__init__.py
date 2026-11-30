"""Privacy-preserving real-time ad bidding and contextual relevance engine."""
import os as _os

# The engine runs one process per core (uvicorn --workers N). Multi-threaded BLAS inside
# each process oversubscribes the CPU and wrecks tail latency, so default to one thread.
# Must run before numpy is first imported; explicit settings in the environment win.
for _v in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    _os.environ.setdefault(_v, "1")

__version__ = "0.1.0"
