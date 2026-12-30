"""Postgres persistence for recovery runs through pg8000.

When PGHOST is configured the recovery result is written to
real Postgres tables: drivers, dispatch offers, the telemetry
dead letter queue, fare quotes and confirmations, the trip
ledger, driver payouts, earnings adjustments and a run
snapshot.  Every statement is parameterised, the whole write
runs in one transaction, and connections and cursors are
closed in finally blocks so a failed write never leaks a
session into the next request.
"""

from . import audit_trail, config, geo, reporting

TABLES = (
    "drivers", "dispatch_offers", "telemetry_dlq", "fare_quotes",
    "fare_confirmations", "trip_ledger", "driver_payouts",
    "earnings_adjustments", "recovery_snapshots",
)

STATEMENTS = {
    "driver": (
        "INSERT INTO drivers (driver_id, status, zone, "
        "last_heartbeat) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (driver_id) DO UPDATE SET "
        "status = EXCLUDED.status, zone = EXCLUDED.zone, "
        "last_heartbeat = EXCLUDED.last_heartbeat"),
    "offer": (
        "INSERT INTO dispatch_offers (dispatch_key, driver_id, "
        "zone) VALUES (%s, %s, %s) "
        "ON CONFLICT (dispatch_key) DO UPDATE SET "
        "driver_id = EXCLUDED.driver_id, zone = EXCLUDED.zone"),
    "dlq": (
        "INSERT INTO telemetry_dlq (ping_id, driver_id, reason, "
        "quarantined_at) VALUES (%s, %s, %s, %s) "
        "ON CONFLICT (ping_id) DO UPDATE SET "
        "driver_id = EXCLUDED.driver_id, reason = EXCLUDED.reason, "
        "quarantined_at = EXCLUDED.quarantined_at"),
    "quote": (
        "INSERT INTO fare_quotes (quote_id, base_cents, "
        "locked_multiplier, current_multiplier, expires_at) "
        "VALUES (%s, %s, %s, %s, %s) "
        "ON CONFLICT (quote_id) DO UPDATE SET "
        "base_cents = EXCLUDED.base_cents, "
        "locked_multiplier = EXCLUDED.locked_multiplier, "
        "current_multiplier = EXCLUDED.current_multiplier, "
        "expires_at = EXCLUDED.expires_at"),
    "confirmation": (
        "INSERT INTO fare_confirmations (quote_id, status, "
        "fare_cents) VALUES (%s, %s, %s) "
        "ON CONFLICT (quote_id) DO UPDATE SET "
        "status = EXCLUDED.status, fare_cents = EXCLUDED.fare_cents"),
    "ledger": (
        "INSERT INTO trip_ledger (trip_id, driver_id, "
        "amount_cents) VALUES (%s, %s, %s) "
        "ON CONFLICT (trip_id) DO NOTHING"),
    "payout": (
        "INSERT INTO driver_payouts (driver_id, paid_cents) "
        "VALUES (%s, %s) "
        "ON CONFLICT (driver_id) DO UPDATE SET "
        "paid_cents = EXCLUDED.paid_cents"),
    "adjustment": (
        "INSERT INTO earnings_adjustments (driver_id, "
        "amount_cents, reason) VALUES (%s, %s, %s) "
        "ON CONFLICT (driver_id, reason) DO UPDATE SET "
        "amount_cents = EXCLUDED.amount_cents"),
    "snapshot": (
        "INSERT INTO recovery_snapshots (snapshot_key, "
        "ghost_offers, lag, fare_mismatches, drift_cents, "
        "payload, summary_digest) VALUES (%s, %s, %s, %s, %s, "
        "%s, %s) "
        "ON CONFLICT (snapshot_key) DO UPDATE SET "
        "ghost_offers = EXCLUDED.ghost_offers, "
        "lag = EXCLUDED.lag, "
        "fare_mismatches = EXCLUDED.fare_mismatches, "
        "drift_cents = EXCLUDED.drift_cents, "
        "payload = EXCLUDED.payload, "
        "summary_digest = EXCLUDED.summary_digest"),
}


def statement_plan():
    """Parameterised statement inventory for operator review."""
    return {name: {"placeholders": sql.count("%s"), "sql": sql}
            for name, sql in sorted(STATEMENTS.items())}


def connect(cfg):
    """Open one Postgres connection through the pg8000 driver."""
    import pg8000.dbapi

    return pg8000.dbapi.connect(**config.postgres_settings(cfg))


def health_check(cfg):
    """True when Postgres answers a real SELECT 1 round trip."""
    if not cfg.get("PGHOST"):
        return False
    connection = connect(cfg)
    try:
        cursor = connection.cursor()
        try:
            cursor.execute("SELECT 1")
            row = cursor.fetchone()
            return bool(row) and row[0] == 1
        finally:
            cursor.close()
    finally:
        connection.close()


def _execute_many(cursor, name, rows):
    sql = STATEMENTS[name]
    count = 0
    for row in rows:
        cursor.execute(sql, row)
        count += 1
    return count


def persist_recovery(dataset, result, cfg, snapshot_key="latest"):
    """Write one recovery run to Postgres in a single transaction."""
    if not cfg.get("PGHOST"):
        return None
    now = dataset["now"]
    counts = {}
    connection = connect(cfg)
    try:
        cursor = connection.cursor()
        try:
            counts["drivers"] = _execute_many(cursor, "driver", [
                (row["driver_id"], row["status"], row["zone"],
                 row["last_heartbeat"]) for row in dataset["drivers"]])
            counts["offers"] = _execute_many(cursor, "offer", [
                (row["dispatch_key"], row["driver_id"], row["zone"])
                for row in result["dispatch"]["offers"]])
            counts["dlq"] = _execute_many(cursor, "dlq", [
                (row.get("ping_id"), row.get("driver_id") or "",
                 geo.ping_reason(row) or "invalid", now)
                for row in result["telemetry"]["dlq"]])
            counts["quotes"] = _execute_many(cursor, "quote", [
                (row["quote_id"], row["base_cents"],
                 str(row["locked_multiplier"]),
                 str(row["current_multiplier"]), row["expires_at"])
                for row in dataset["quotes"]])
            counts["confirmations"] = _execute_many(
                cursor, "confirmation", [
                    (row["quote_id"], row["status"], row["fare_cents"])
                    for row in result["fares"]["results"]
                    if row["status"] != 404])
            counts["ledger"] = _execute_many(cursor, "ledger", [
                (row["trip_id"], row["driver_id"], row["amount_cents"])
                for row in dataset["ledger"]])
            counts["payouts"] = _execute_many(cursor, "payout", [
                (row["driver_id"], row["paid_cents"])
                for row in dataset["payouts"]])
            counts["adjustments"] = _execute_many(cursor, "adjustment", [
                (row["driver_id"], row["amount_cents"], row["reason"])
                for row in result["ledger"]["adjustments"]])
            cursor.execute(STATEMENTS["snapshot"], (
                snapshot_key, result["ghost_offers"], result["lag"],
                result["fare_mismatches"], result["drift_cents"],
                reporting.summary_json(result),
                reporting.summary_digest(result)))
            counts["snapshots"] = 1
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            cursor.close()
    finally:
        connection.close()
    counts["snapshot_key"] = snapshot_key
    counts["summary_digest"] = reporting.summary_digest(result)
    counts["audit_head"] = audit_trail.digest_payload(
        reporting.summary_dict(result))
    return counts
