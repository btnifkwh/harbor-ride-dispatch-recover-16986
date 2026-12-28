-- Postgres 16 schema for the containerised replay.
-- The offline core mirrors these tables with plain dicts so the same
-- recovery logic runs with zero third party drivers installed.
CREATE TABLE IF NOT EXISTS drivers (
    driver_id TEXT PRIMARY KEY,
    status TEXT NOT NULL CHECK (status IN ('online', 'offline')),
    zone TEXT NOT NULL,
    last_heartbeat BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS dispatch_requests (
    dispatch_key TEXT PRIMARY KEY,
    zone TEXT NOT NULL,
    rider_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS telemetry_dlq (
    ping_id TEXT PRIMARY KEY,
    driver_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    quarantined_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS fare_quotes (
    quote_id TEXT PRIMARY KEY,
    base_cents INTEGER NOT NULL CHECK (base_cents >= 0),
    locked_multiplier NUMERIC(6, 4) NOT NULL,
    expires_at BIGINT NOT NULL
);
CREATE TABLE IF NOT EXISTS trip_ledger (
    trip_id TEXT PRIMARY KEY,
    driver_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS earnings_adjustments (
    adjustment_id BIGSERIAL PRIMARY KEY,
    driver_id TEXT NOT NULL,
    amount_cents INTEGER NOT NULL,
    reason TEXT NOT NULL
);
-- Append-only guard: history rows are evidence and must never be edited.
CREATE OR REPLACE FUNCTION forbid_ledger_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'trip_ledger is append-only';
END;
$$ LANGUAGE plpgsql;
DROP TRIGGER IF EXISTS trip_ledger_no_update ON trip_ledger;
CREATE TRIGGER trip_ledger_no_update
    BEFORE UPDATE OR DELETE ON trip_ledger
    FOR EACH ROW EXECUTE FUNCTION forbid_ledger_mutation();
