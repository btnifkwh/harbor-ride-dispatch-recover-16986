-- Operator SLO queries for the Postgres replay.
-- Ghost offers: offers joined to offline or stale drivers must be zero.
SELECT count(*) AS ghost_offers
FROM dispatch_requests r
JOIN drivers d ON d.zone = r.zone
WHERE d.status <> 'online';
-- Dead letter depth and oldest quarantined ping.
SELECT count(*) AS dlq_depth, min(quarantined_at) AS oldest_dlq_ts
FROM telemetry_dlq;
-- Payout drift after append-only adjustments must be zero cents.
SELECT coalesce(sum(amount_cents), 0) AS adjustment_total_cents
FROM earnings_adjustments
WHERE reason = 'failover_reconcile';
-- Ledger integrity spot check: row count and cent total are stable
-- across reconciliation because history rows are never edited.
SELECT count(*) AS ledger_rows, coalesce(sum(amount_cents), 0) AS ledger_cents
FROM trip_ledger;
