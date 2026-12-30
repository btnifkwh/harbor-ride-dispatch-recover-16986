"""Recovery service level metrics assembled from stage output.

The four incident service levels are ghost offers, telemetry
lag, fare mismatches and payout drift in cents.  This module
combines the stage results into the flat metric mapping the
CLI prints, the HTTP summary returns and the snapshot table
stores, so every surface reports identical numbers for the
same run.  Supporting counts ride along for operator context.
"""

SLO_KEYS = ("ghost_offers", "lag", "fare_mismatches", "drift_cents")


def build_metrics(dispatch_out, telemetry_out, fare_out, ledger_out):
    """Flat metric mapping for one recovery run."""
    return {
        "ghost_offers": dispatch_out["ghost_offers"],
        "offers": len(dispatch_out["offers"]),
        "dispatch_201": dispatch_out["statuses"].count(201),
        "dispatch_409": dispatch_out["statuses"].count(409),
        "processed_pings": telemetry_out["processed"],
        "dlq_count": telemetry_out["dlq_count"],
        "lag": telemetry_out["lag"],
        "fare_mismatches": fare_out["fare_mismatches"],
        "fare_200": sum(1 for row in fare_out["results"]
                        if row["status"] == 200),
        "fare_409": sum(1 for row in fare_out["results"]
                        if row["status"] == 409),
        "fare_404": sum(1 for row in fare_out["results"]
                        if row["status"] == 404),
        "drift_cents": ledger_out["drift_cents"],
        "adjustments": len(ledger_out["adjustments"]),
        "adjustment_cents": sum(row["amount_cents"]
                                for row in ledger_out["adjustments"]),
        "ledger_unchanged": (
            ledger_out["ledger_hash_before"]
            == ledger_out["ledger_hash_after"]),
    }


def slo_status(metrics):
    """Per service level pass flags plus the overall verdict."""
    status = {key: metrics[key] == 0 for key in SLO_KEYS}
    status["ledger_unchanged"] = bool(metrics["ledger_unchanged"])
    status["all_met"] = all(status.values())
    return status


def slo_met(metrics):
    return slo_status(metrics)["all_met"]


def metric_delta(before, after):
    """Change per numeric metric between two runs."""
    delta = {}
    for key in sorted(after):
        if isinstance(after[key], int) and isinstance(before.get(key), int):
            delta[key] = after[key] - before[key]
    return delta
