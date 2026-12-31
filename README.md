# Harbor ride dispatch recovery 16986

Version 3.0.0. Single-command offline container build and
clean-room execution path:

    docker compose build
    docker compose run --rm verify
    docker compose down -v --remove-orphans

The verify service runs the full suite directly against the
mounted workspace, so it judges the workspace exactly as
staged: the starting baseline exits nonzero and a correct
repair exits 0. It runs against real Postgres 16.4, real
Redis 7.2 and the HTTP api service on an internal bridge
network, and the api service mounts environment/app
read-only so it serves the staged source. The offline full
matrix audit pipeline, which replays every variant in scratch
copies, is the local path:

    sh audit/verify_all.sh

That command proves the starting workspace fails, the
reference and alternative implementations pass, negative
controls are rejected, mutants are killed, milestones
replay, the compliance scan is clean, and the tree seals
under audit/SHA256SUMS.

## Incident in one paragraph

A ride-hailing dispatch and settlement service degraded four
ways at once. Stale heartbeats matched offline ghost drivers
while parallel retries fanned one dispatch_key into many
offers. Corrupt GPS pings with NaN or out of bounds
coordinates stopped the surge worker drain with no dead
letter queue, stranding thousands of valid updates. Surge
rollovers repriced confirmed fares at the current multiplier
instead of the locked quote and expired quotes still
confirmed. Failover left payout drift that the reconciler
hid by rewriting historical trip ledger rows. Recovery means
zero ghost offers, one 201 and fifteen 409 responses for a
sixteen way retry storm, lag zero with every poison ping
quarantined, zero fare mismatches, expired quotes rejected,
and zero cent drift closed only by append-only adjustment
rows over an unchanged ledger hash.

## Layout

environment/app holds the stage modules dispatch_api,
surge_worker, fare_lock and earnings_reconciler composed by
recovery.py, plus configuration, validation, models,
geography, heartbeat, money, idempotency, audit trail,
metrics, reporting, seed data, the pg8000 Postgres sink, the
Redis cache store, the HTTP server and the CLI.
environment/db/init/01_schema.sql is the single Postgres
init file. environment/fixtures/incident.json is a small
hand sized dataset. requirements.lock pins pg8000 1.31.2 and
redis 5.2.1 with their transitive dependencies, installed in
the image with pip. spdx_inventory.json records every
component license. solution/solve.sh applies the reference
patch by default and the alternative patch with ALT=1, using
the shipped patch applier. Milestones and checkpoints carry
the m1 to m4 dependency graph and checkpoint verify scripts.
Audit holds the verification runners and their measured
outputs.

## Operator runbook

Build once, run verify, read the suite output, then tear the
stack down with volumes removed so no state leaks into the
next run. The api service serves GET /health, GET /summary,
POST /recovery and the stage routes under /api/v1. Health
performs a real Postgres SELECT 1 and a real Redis PING.
POST /recovery persists drivers, offers, dead letter rows,
quotes, confirmations, ledger rows, payouts, adjustments and
a snapshot to Postgres in one transaction, then caches the
canonical summary at harbor:recovery:summary with offer and
dead letter identifier sets beside it. The solve service
mounts only environment, instruction.md and
requirements.lock, and replays the seeded incident.

## Evidence notes

Host live compose evidence is recorded in
audit/live_compose_proof.txt, and the real external model
blind trial evidence is recorded beside it in audit. Live
Postgres, Redis and HTTP behaviour is exercised by
tests/test_live_integration.py whenever the compose verify
environment is present, and that suite is part of the
reference and alternative runs in audit/verify_all.py.
