"""Operator entrypoint: replay the incident and print recovery metrics.

Usage inside the pinned container or the offline sandbox:
    python3 -m environment.app.cli
Exit code is 0 only when every recovery SLO holds, so the same command
serves as a smoke gate in compose, CI and the clean-room replay.
"""
import json
import sys

from environment.app.recovery import run_recovery
from environment.seed_dispatch import build_dataset

SLO_KEYS = ("ghost_offers", "lag", "fare_mismatches", "drift_cents")


def main():
    metrics = run_recovery(build_dataset())
    summary = {k: metrics[k] for k in (
        "ghost_offers", "offers", "dispatch_201", "dispatch_409",
        "processed_pings", "dlq_count", "lag", "fare_mismatches",
        "fare_409", "drift_cents", "adjustments", "ledger_unchanged")}
    print(json.dumps(summary, indent=2, sort_keys=True))
    ok = all(metrics[k] == 0 for k in SLO_KEYS) and metrics["ledger_unchanged"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
