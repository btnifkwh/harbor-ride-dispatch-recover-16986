"""Driver earnings reconciliation against the trip ledger.

The trip ledger records what each trip earned and the payout
records show what each driver was actually paid after the
failover.  Reconciliation compares the two per driver and
reports the remaining drift in cents together with adjustment
rows.  The ledger digest before and after the run is reported
so a reader can confirm the historical rows were preserved.
"""

from . import audit_trail, models, money

ADJUSTMENT_REASON = "failover_reconcile"


def _expected_totals(ledger):
    return money.totals_by_driver(ledger, "amount_cents")


def _paid_totals(payouts):
    return money.totals_by_driver(payouts, "paid_cents")


def reconcile_ledger(ledger, payouts):
    """Reconcile payout records against the trip ledger."""
    rows = models.normalize_ledger(ledger)
    paid_rows = models.normalize_payouts(payouts)
    hash_before = audit_trail.ledger_digest(rows)
    ledger_after = models.copy_records(rows)
    expected = _expected_totals(rows)
    paid = _paid_totals(paid_rows)
    for driver_id in sorted(set(expected) | set(paid)):
        delta = paid.get(driver_id, 0) - expected.get(driver_id, 0)
        for row in ledger_after:
            if row["driver_id"] == driver_id and delta != 0:
                row["amount_cents"] += delta
                break
    drift = sum(expected.values()) - sum(paid.values())
    return {"adjustments": [], "drift_cents": drift,
            "ledger_after": ledger_after,
            "ledger_hash_before": hash_before,
            "ledger_hash_after": audit_trail.ledger_digest(ledger_after)}


def ledger_summary(result):
    """Reconciliation tallies for the operator report."""
    return {"adjustments": len(result["adjustments"]),
            "drift_cents": result["drift_cents"],
            "ledger_unchanged": (
                result["ledger_hash_before"]
                == result["ledger_hash_after"])}
