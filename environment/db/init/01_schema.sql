-- Harbor dispatch recovery schema for PostgreSQL 16.4.
-- One init file owns every table, index and guard trigger.
CREATE TABLE IF NOT EXISTS drivers (
    driver_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('online', 'offline')),
    zone TEXT NOT NULL,
    last_heartbeat BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS drivers_zone_status_idx
    ON drivers (zone, status);

CREATE TABLE IF NOT EXISTS dispatch_offers (
    dispatch_key TEXT PRIMARY KEY,
    driver_id TEXT NOT NULL,
    zone TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS dispatch_offers_driver_idx
    ON dispatch_offers (driver_id);

CREATE TABLE IF NOT EXISTS telemetry_dlq (
    ping_id TEXT PRIMARY KEY,
    driver_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    quarantined_at BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS telemetry_dlq_driver_idx
    ON telemetry_dlq (driver_id);

CREATE TABLE IF NOT EXISTS fare_quotes (
    quote_id TEXT PRIMARY KEY,
    base_cents BIGINT NOT NULL CHECK (base_cents >= 0),
    locked_multiplier NUMERIC(8, 4) NOT NULL,
    current_multiplier NUMERIC(8, 4) NOT NULL,
    expires_at BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS fare_confirmations (
    quote_id TEXT PRIMARY KEY,
    status INTEGER NOT NULL CHECK (status IN (200, 404, 409)),
    fare_cents BIGINT
);

CREATE TABLE IF NOT EXISTS trip_ledger (
    trip_id TEXT PRIMARY KEY,
    driver_id TEXT NOT NULL,
    amount_cents BIGINT NOT NULL
);
CREATE INDEX IF NOT EXISTS trip_ledger_driver_idx
    ON trip_ledger (driver_id);

CREATE TABLE IF NOT EXISTS driver_payouts (
    driver_id TEXT PRIMARY KEY,
    paid_cents BIGINT NOT NULL
);

CREATE TABLE IF NOT EXISTS earnings_adjustments (
    adjustment_id BIGSERIAL PRIMARY KEY,
    driver_id TEXT NOT NULL,
    amount_cents BIGINT NOT NULL,
    reason TEXT NOT NULL,
    UNIQUE (driver_id, reason)
);
CREATE INDEX IF NOT EXISTS earnings_adjustments_driver_idx
    ON earnings_adjustments (driver_id);

CREATE TABLE IF NOT EXISTS recovery_snapshots (
    snapshot_key TEXT PRIMARY KEY,
    ghost_offers BIGINT NOT NULL,
    lag BIGINT NOT NULL,
    fare_mismatches BIGINT NOT NULL,
    drift_cents BIGINT NOT NULL,
    payload TEXT NOT NULL,
    summary_digest TEXT NOT NULL
);

CREATE OR REPLACE FUNCTION forbid_ledger_mutation()
RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'trip_ledger is append only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trip_ledger_no_update ON trip_ledger;
CREATE TRIGGER trip_ledger_no_update
    BEFORE UPDATE OR DELETE ON trip_ledger
    FOR EACH ROW EXECUTE FUNCTION forbid_ledger_mutation();
