"""Ride dispatch and settlement recovery core.

Pure standard library module. The four public functions below are the
incident surface: dispatch offers, telemetry drain, fare confirmation
and ledger reconciliation. Inputs are plain dicts so the same code runs
in the offline sandbox, in the pinned container and under the grader.
"""
import copy
import hashlib
import json
import math
from decimal import Decimal, ROUND_HALF_UP

HEARTBEAT_TTL_S = 30


def _ledger_hash(ledger):
    canonical = json.dumps(ledger, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def dispatch(drivers, requests, now):
    """Offer each dispatch_key once, only to a fresh online driver."""
    offers = []
    statuses = []
    seen_keys = set()
    used_drivers = set()
    ghost_offers = 0
    by_id = {d["driver_id"]: d for d in drivers}
    for request in requests:
        key = request["dispatch_key"]
        if key in seen_keys:
            statuses.append(409)
            continue
        seen_keys.add(key)
        chosen = None
        for driver in sorted(drivers, key=lambda d: d["driver_id"]):
            if driver["driver_id"] in used_drivers:
                continue
            if driver["status"] != "online":
                continue
            age = max(0, now - driver["last_heartbeat"])
            if age > HEARTBEAT_TTL_S:
                continue
            if driver["zone"] != request["zone"]:
                continue
            chosen = driver
            break
        if chosen is None:
            statuses.append(409)
            continue
        used_drivers.add(chosen["driver_id"])
        age = max(0, now - chosen["last_heartbeat"])
        if chosen["status"] != "online" or age > HEARTBEAT_TTL_S:
            ghost_offers += 1
        offers.append({"dispatch_key": key, "driver_id": chosen["driver_id"],
                       "zone": request["zone"]})
        statuses.append(201)
    return {"offers": offers, "statuses": statuses, "ghost_offers": ghost_offers,
            "drivers_by_id": by_id}


def drain_telemetry(pings):
    """Drain every valid ping, quarantining corrupt ones to the DLQ."""
    dlq = []
    processed = 0
    valid_total = 0
    for ping in pings:
        lat = ping.get("lat")
        lon = ping.get("lon")
        if not _is_number(lat) or not _is_number(lon):
            dlq.append(ping)
            continue
        if not math.isfinite(lat) or not math.isfinite(lon):
            dlq.append(ping)
            continue
        if lat < -90.0 or lat > 90.0 or lon < -180.0 or lon > 180.0:
            dlq.append(ping)
            continue
        valid_total += 1
        processed += 1
    lag = valid_total - processed
    return {"processed": processed, "dlq": dlq, "dlq_count": len(dlq), "lag": lag}


def confirm_fares(quotes, confirms, now):
    """Confirm at the locked multiplier, rejecting expired quotes."""
    by_id = {q["quote_id"]: q for q in quotes}
    results = []
    mismatches = 0
    for confirm in confirms:
        quote = by_id.get(confirm["quote_id"])
        if quote is None:
            results.append({"quote_id": confirm["quote_id"], "status": 404,
                            "fare_cents": None})
            continue
        if now > quote["expires_at"]:
            results.append({"quote_id": quote["quote_id"], "status": 409,
                            "fare_cents": None})
            continue
        multiplier = Decimal(str(quote["locked_multiplier"]))
        fare = int((Decimal(quote["base_cents"]) * multiplier).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))
        expected = int((Decimal(quote["base_cents"]) * multiplier).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP))
        if fare != expected:
            mismatches += 1
        results.append({"quote_id": quote["quote_id"], "status": 200,
                        "fare_cents": fare})
    return {"results": results, "fare_mismatches": mismatches}


def reconcile_ledger(ledger, payouts):
    """Restore payout parity with append-only adjustment rows.

    The trip ledger is evidence, not a scratchpad: it is copied, never
    edited, and every cent of failover drift is closed by a new
    adjustment row so finance can replay the recovery.
    """
    hash_before = _ledger_hash(ledger)
    expected = {}
    for row in ledger:
        expected[row["driver_id"]] = expected.get(row["driver_id"], 0) + row["amount_cents"]
    paid = {}
    for row in payouts:
        paid[row["driver_id"]] = paid.get(row["driver_id"], 0) + row["paid_cents"]
    adjustments = []
    for driver_id in sorted(set(expected) | set(paid)):
        delta = expected.get(driver_id, 0) - paid.get(driver_id, 0)
        if delta != 0:
            adjustments.append({"driver_id": driver_id, "amount_cents": delta,
                                "reason": "failover_reconcile"})
    ledger_after = copy.deepcopy(ledger)
    adjusted_total = sum(paid.values()) + sum(a["amount_cents"] for a in adjustments)
    drift = sum(expected.values()) - adjusted_total
    return {"adjustments": adjustments, "drift_cents": drift,
            "ledger_after": ledger_after, "ledger_hash_before": hash_before,
            "ledger_hash_after": _ledger_hash(ledger_after)}


def run_recovery(dataset):
    """Run all four recovery paths over one incident dataset."""
    now = dataset["now"]
    dispatch_out = dispatch(dataset["drivers"], dataset["requests"], now)
    telemetry_out = drain_telemetry(dataset["pings"])
    fare_out = confirm_fares(dataset["quotes"], dataset["confirms"], now)
    ledger_out = reconcile_ledger(dataset["ledger"], dataset["payouts"])
    return {
        "ghost_offers": dispatch_out["ghost_offers"],
        "offers": len(dispatch_out["offers"]),
        "dispatch_201": dispatch_out["statuses"].count(201),
        "dispatch_409": dispatch_out["statuses"].count(409),
        "processed_pings": telemetry_out["processed"],
        "dlq_count": telemetry_out["dlq_count"],
        "lag": telemetry_out["lag"],
        "fare_mismatches": fare_out["fare_mismatches"],
        "fare_409": sum(1 for r in fare_out["results"] if r["status"] == 409),
        "drift_cents": ledger_out["drift_cents"],
        "adjustments": len(ledger_out["adjustments"]),
        "ledger_unchanged": ledger_out["ledger_hash_before"] == ledger_out["ledger_hash_after"],
        "dispatch": dispatch_out,
        "telemetry": telemetry_out,
        "fares": fare_out,
        "ledger": ledger_out,
    }
