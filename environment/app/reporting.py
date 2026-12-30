"""Operator facing summaries of a recovery run.

The summary is the small stable mapping shared by the CLI, the
HTTP summary route, the Redis cache value and the Postgres
snapshot payload.  Keeping its construction in one module means
a cached summary and a freshly computed summary for the same
run are byte identical, which the live integration checks rely
on when they compare the cache against the database.
"""

import json

from . import audit_trail, metrics

SUMMARY_KEYS = (
    "ghost_offers", "offers", "dispatch_201", "dispatch_409",
    "processed_pings", "dlq_count", "lag", "fare_mismatches",
    "fare_409", "drift_cents", "adjustments", "ledger_unchanged",
)


def summary_dict(result):
    """Stable summary mapping extracted from a run result."""
    return {key: result[key] for key in SUMMARY_KEYS}


def summary_json(result):
    """Canonical summary text for cache and snapshot storage."""
    return audit_trail.canonical_json(summary_dict(result))


def summary_digest(result):
    return audit_trail.digest_payload(summary_dict(result))


def pretty_summary(result):
    """Indented summary text for terminal output."""
    return json.dumps(summary_dict(result), indent=2, sort_keys=True)


def status_line(result):
    """One line verdict naming any service level still open."""
    status = metrics.slo_status(result)
    if status["all_met"]:
        return "recovery service levels met"
    open_items = [key for key, met in status.items()
                  if not met and key != "all_met"]
    return "recovery service levels open: " + ", ".join(sorted(open_items))


def offer_rows(result):
    """Offer records from a run, copied for safe serialisation."""
    return [dict(offer) for offer in result["dispatch"]["offers"]]


def dlq_ids(result):
    """Quarantined ping identifiers in arrival order."""
    return [ping.get("ping_id") for ping in result["telemetry"]["dlq"]]


def adjustment_rows(result):
    return [dict(row) for row in result["ledger"]["adjustments"]]
