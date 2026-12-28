# Harbor ride dispatch recovery 16986

Single-command offline container build and clean-room execution path:

    docker compose build
    docker compose run --rm app
    docker compose down -v --remove-orphans

No Docker daemon on the box? The identical recovery and grader run in
the local sandbox with zero third party packages installed:

    bash audit/verify_all.sh

That command proves the broken baseline fails, the reference and the
alternative implementation pass, cheating controls are rejected,
mutants are killed, milestones replay, and the tree seals under
audit/SHA256SUMS. Pinned images only: python:3.12.7-slim-bookworm and
postgres:16.4-alpine3.20. Runtime code is standard library only, so
the image build needs no package index and no wheelhouse. Resource
caps in compose: 2 CPUs and 1.5 GB across the stack.

## Incident in one paragraph

A ride-hailing dispatch and settlement service degraded four ways at
once. Stale heartbeats matched offline ghost drivers while parallel
retries fanned one dispatch_key into many offers. Corrupt GPS pings
with NaN or out of bounds coordinates stopped the surge worker drain
with no dead letter queue, stranding thousands of valid updates.
Surge rollovers repriced confirmed fares at the current multiplier
instead of the locked quote and expired quotes still confirmed.
Failover left payout drift that the legacy reconciler hid by rewriting
historical trip ledger rows. Recovery means zero ghost offers, one
201 and fifteen 409 responses for a sixteen way retry storm, lag zero
with every poison ping quarantined, zero fare mismatches, expired
quotes rejected, and zero cent drift closed only by append-only
adjustment rows over an unchanged ledger hash.

## Layout

environment/app holds the four incident surfaces dispatch_api,
surge_worker, fare_lock and earnings_reconciler over recovery.py.
environment/seed_dispatch.py builds the deterministic synthetic
dataset from seed 416986: 220 drivers, 3200 valid pings, 38 poison
pings, 40 quotes and 60 ledger trips. environment/schema.sql is the
Postgres 16 schema including the append-only ledger trigger.
solution/solve.sh applies solution/reference.patch with a standard
library patch applier, because the slim runtime carries no git or
patch binary. solution/alt_impl.patch is a second, independently
structured implementation that passes the same behavioural grader.
tests holds the grader plus the anti-cheat suite. milestones and
checkpoints carry the M1 to M4 dependency graph, snapshots and trace.
audit holds the verification runners and their real measured outputs.

## Operator runbook

Build once, run the app service, read the JSON metrics, then tear the
stack down with volumes removed so no state leaks into the next run.
The app service mounts only environment, read only. The grader service
sits behind the grade profile and is the only service that mounts
tests. Solution, checkpoints and audit are never mounted into a solve
container. Exit code from the app CLI is zero only when ghost offers,
lag, fare mismatches and drift are all zero and the ledger is
unchanged, so the same command gates compose, CI and clean-room
replay.

## Honesty notes

Authoring sandbox had no Docker daemon, so container timings are not
claimed here. Every number in audit was measured by running the
scripts in this repository in the local sandbox. The compose file is
provided for the containerised replay with pinned versions and clean
teardown. The isolated trial is a clean-room replay of the reference
submission with the grader withheld during solve, recorded with real
durations in audit/model_trial_log.jsonl.

## API surface

environment/app/server.py exposes the recovery core over HTTP with
the standard library only: GET /health, POST /api/v1/dispatch,
POST /api/v1/dispatch/batch, POST /api/v1/telemetry/drain,
POST /api/v1/fares/confirm and POST /api/v1/earnings/reconcile.
A lock serialises the stateful dispatch front door, so a sixteen way
threaded retry storm over the service still creates exactly one
offer and fifteen conflicts. tests/test_api.py covers the routes, the
storm and a real socket round trip. tests/test_properties.py adds
seeded property tests: hundreds of randomised dispatch, telemetry,
fare and ledger incidents asserting the invariants directly.

## Rollback and teardown verification

Rollback is a file restore, not a data migration: the trip ledger was
never edited, so reverting environment/app/recovery.py to the M1
checkpoint snapshot returns the exact incident baseline, and the
append-only adjustment rows remain as the audit record of the
recovery. After docker compose down with volumes removed, verify
teardown with docker compose ps and docker volume ls; both must show
no project resources before the next clean-room run. Operator SLO
queries for the Postgres replay live in environment/queries.sql.
