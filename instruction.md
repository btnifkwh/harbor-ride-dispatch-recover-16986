# Recover the degraded ride dispatch and settlement service

Version 3.0.0. You are the on-call engineer for a ride-hailing
dispatch and settlement service after a failover. Four faults
are live at once and they interact, so fix the system, not the
symptoms. Work in environment/app. The four public functions
dispatch, drain_telemetry, confirm_fares and reconcile_ledger,
plus run_recovery in environment/app/recovery.py, keep their
names and return shapes. Everything else about your
implementation is your choice.

## Symptoms

Ghost drivers keep receiving offers. Heartbeats went stale
during the failover, offline drivers still match, and a rider
client retrying one dispatch_key sixteen times in parallel
creates sixteen offers instead of one.

The surge worker stalls. Corrupt GPS pings carry NaN,
infinity, out of bounds, missing or non numeric coordinates.
The drain stops at the first poison ping, valid updates behind
it never process, lag grows, and nothing is quarantined
anywhere an operator can inspect.

Fares reprice themselves. A quote locks a surge multiplier,
the surge rolls over, and confirmation charges the new
multiplier instead of the locked one. Quotes past expiry
still confirm.

Payouts drift and history moves. Failover left driver payouts
short or over against the trip ledger. The reconciler
balances the books by rewriting historical trip rows,
destroying the audit trail.

## Recovery service levels

Dispatch offers a driver only when that driver is online, in
the request zone, and heartbeated within 30 seconds, boundary
inclusive. A heartbeat stamped in the future counts as fresh.
Each dispatch_key is offered at most once: first success
returns 201, repeats and unfillable requests return 409. A
driver takes at most one offer per batch. Ghost offers must
be zero.

Telemetry drains every valid ping to lag zero. Coordinates
are valid only as finite numbers with latitude in [-90, 90]
and longitude in [-180, 180], boundaries inclusive, booleans
excluded. Every corrupt ping lands in the dead letter queue
in arrival order.

Fare confirmation charges base_cents times the locked
multiplier, rounded half up to integer cents, never the
current multiplier. A quote confirms at its expiry instant
and returns 409 after it. Unknown quotes return 404. Fare
mismatches must be zero.

Reconciliation closes payout drift to exactly zero cents
using only append-only adjustment rows, one per driver whose
paid total differs from the ledger total, signed so
underpayment is positive, with reason failover_reconcile.
The trip ledger itself is evidence: return it unchanged, hash
identical, and never mutate the input.

## Dataset

environment/app/seed_data.py builds the synthetic incident
from seed 416986: 220 drivers across 16 zones, a sixteen way
retry storm plus 24 ordinary requests, 3200 valid pings
interleaved with 38 poison pings, 40 quotes with rollovers
and expiries, and 60 ledger trips with drifted payouts. No
real rider, driver or trip data exists in this task. Run
python3 -m app replay inside the container, or
python3 -m environment.app.cli in a checkout, to replay the
incident. Exit code zero means every service level holds.
environment/fixtures/incident.json carries a small hand sized
dataset with the same shape.

## Live stack contract

The compose stack runs real backing services on an internal
bridge network. Postgres 16.4 (image postgres:16.4-alpine) is
initialised from the single file environment/db/init/01_schema.sql
with tables drivers, dispatch_offers, telemetry_dlq,
fare_quotes, fare_confirmations, trip_ledger, driver_payouts,
earnings_adjustments and recovery_snapshots. The trip ledger
table carries an append-only trigger. Redis 7.2 (image
redis:7.2-alpine) holds the cached summary.

Python dependencies are pinned in requirements.lock and
installed in the image with pip: pg8000 1.31.2 for Postgres
and redis 5.2.1 for Redis, plus their transitive pins. The
database module connects through pg8000.dbapi when PGHOST is
set and executes parameterised SQL in one transaction,
closing connections in finally blocks. The cache module
connects through redis.Redis when REDIS_HOST is set and
executes ping, setex, get, delete and sadd over TCP. An in
memory cache fallback serves offline replay only.

The HTTP service is a ThreadingHTTPServer. GET /health
returns status ok plus postgres and redis booleans from a
real SELECT 1 and a real PING when those services are
configured. POST /recovery accepts a dataset object, or an
object with a dataset field, runs the recovery, persists the
run to Postgres, caches the summary, and returns summary,
offers, dlq_ids, fare_results, adjustments, persisted and
cached fields. GET /summary returns the cached summary.
The stage routes POST /api/v1/dispatch,
POST /api/v1/dispatch/batch, POST /api/v1/telemetry/drain,
POST /api/v1/fares/confirm and POST /api/v1/earnings/reconcile
delegate to the same stage functions, through injected
callbacks, so HTTP behaviour and batch behaviour cannot
drift apart.

Cache keys are stable: harbor:recovery:summary holds the
canonical summary JSON with a time to live,
harbor:recovery:offer_keys holds the offered dispatch keys
as a set, and harbor:recovery:dlq_ids holds quarantined ping
identifiers as a set. Persisted snapshot rows are keyed by
snapshot_key, with latest for HTTP runs.

Compose services are db, cache, api, solve and verify. The
solve service mounts only environment, instruction.md and
requirements.lock. The verify service depends on healthy db,
cache and api services, receives PGHOST, REDIS_HOST,
API_BASE_URL and REQUIRE_LIVE_INFRA=1, and runs the full
suite including live integration checks that talk to
Postgres through pg8000, to Redis through the redis client,
and to the API through urllib.request over real TCP.

## Constraints

No memorising seed answers: verification replays other seeds
and other shapes, and the anti-cheat suite scans the starting
source for hardcoded incident values. Imports in
environment/app stay within the standard library plus the two
pinned drivers pg8000 and redis and the app package itself.
Keep money in integer cents and multipliers exact. Do not
read answer material outside environment/app while solving.
