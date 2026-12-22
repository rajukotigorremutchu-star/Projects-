"""retrysim: simulate retry policies and circuit breakers against outage scenarios.

Modules:
  policies  backoff schedules, retry policies and a retry budget
  breaker   count-window circuit breaker with closed, open and half-open states
  simulate  deterministic discrete-event simulation of clients and a backend
  cli       command line entry point (run, compare)
"""

__version__ = "0.1.0"
