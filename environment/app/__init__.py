"""Harbor ride dispatch and settlement recovery package.

The package is organised as small stage modules around one
orchestrator.  Dispatch matching, telemetry draining, fare
confirmation and ledger reconciliation each own a module, while
configuration, validation, geography, heartbeat freshness, money
arithmetic, idempotency, metrics, reporting, persistence, caching
and the HTTP surface stay in dedicated modules that the
orchestrator composes.  Importing the package itself has no side
effects and opens no connections, so offline tooling can load any
stage module in isolation.
"""

__version__ = "3.0.0"
__all__ = ["__version__"]
