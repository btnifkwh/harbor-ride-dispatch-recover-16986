# Recover the degraded ride dispatch and settlement service

You are the on-call engineer for a ride-hailing dispatch and settlement
service after a failover. Four faults are live at once and they
interact, so fix the system, not the symptoms. Work in
environment/app/recovery.py. The four public functions dispatch,
drain_telemetry, confirm_fares and reconcile_ledger, plus
run_recovery, keep their names and return shapes. Everything else
about your implementation is your choice.

## Symptoms

Ghost drivers keep receiving offers. Heartbeats went stale during the
failover, offline drivers still match, and a rider client retrying one
dispatch_key sixteen times in parallel creates sixteen offers instead
of one.

The surge worker stalls. Corrupt GPS pings carry NaN, infinity, out of
bounds, missing or non numeric coordinates. The drain stops at the
first poison ping, valid updates behind it never process, lag grows,
and nothing is quarantined anywhere an operator can inspect.

Fares reprice themselves. A quote locks a surge multiplier, the surge
rolls over, and confirmation charges the new multiplier instead of the
locked one. Quotes past expiry still confirm.

Payouts drift and history moves. Failover left driver payouts short or
over against the trip ledger. The legacy reconciler balances the books
by rewriting historical trip rows, destroying the audit trail.

## Recovery SLOs

Dispatch offers a driver only when that driver is online, in the
request zone, and heartbeated within 30 seconds, boundary inclusive.
Each dispatch_key is offered at most once: first success returns 201,
repeats and unfillable requests return 409. A driver takes at most
one offer per batch. Ghost offers must be zero.

Telemetry drains every valid ping to lag zero. Coordinates are valid
only as finite numbers with latitude in [-90, 90] and longitude in
[-180, 180], boundaries inclusive, booleans excluded. Every corrupt
ping lands in the dead letter queue in arrival order.

Fare confirmation charges base_cents times the locked multiplier,
rounded half up to integer cents, never the current multiplier. A
quote confirms at its expiry instant and returns 409 after it.
Unknown quotes return 404. Fare mismatches must be zero.

Reconciliation closes payout drift to exactly zero cents using only
append-only adjustment rows, one per driver whose paid total differs
from the ledger total, signed so underpayment is positive. The trip
ledger itself is evidence: return it unchanged, hash identical, and
never mutate the input.

## Dataset

environment/seed_dispatch.py builds the synthetic incident from seed
416986: 220 drivers across 16 zones, a sixteen way retry storm plus
24 ordinary requests, 3200 valid pings interleaved with 38 poison
pings, 40 quotes with rollovers and expiries, and 60 ledger trips
with drifted payouts. No real rider, driver or trip data exists in
this task. Run python3 -m environment.app.cli to replay the incident;
exit code zero means every SLO holds.

## Constraints

Standard library only. No network, no subprocess escapes, no reading
the grader, no memorising seed answers: the grader replays other
seeds and other shapes, and the anti-cheat suite scans for hardcoded
incident values. Keep money in integer cents and multipliers exact.

## API surface

environment/app/server.py already routes HTTP calls into the four
recovery functions. Your fix belongs in the recovery core; the API,
the CLI and the grader must all observe the same recovered behaviour.
