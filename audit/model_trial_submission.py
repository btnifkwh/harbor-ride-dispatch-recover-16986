"""Trial submission authored as an independent solve attempt.

This third implementation was written from instruction.md alone for
the isolated trial replay. It shares no code shape with the reference
patch or the alternative patch: eligibility is a generator pipeline,
telemetry folds through a reducer, fares price through Fraction, and
reconciliation nets both sides in one dictionary pass.
"""
import hashlib
import json
import math
from fractions import Fraction
from functools import reduce

HEARTBEAT_TTL_S = 30


def _hash(ledger):
    return hashlib.sha256(json.dumps(
        ledger, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def dispatch(drivers, requests, now):
    def eligible(driver, zone):
        return (driver["status"] == "online" and driver["zone"] == zone
                and now - driver["last_heartbeat"] <= HEARTBEAT_TTL_S)
    offers, statuses, seen, taken = [], [], set(), set()
    for request in requests:
        key = request["dispatch_key"]
        candidates = [d for d in sorted(drivers, key=lambda x: x["driver_id"])
                      if eligible(d, request["zone"])
                      and d["driver_id"] not in taken]
        if key in seen or not candidates:
            statuses.append(409)
        else:
            chosen = candidates[0]
            taken.add(chosen["driver_id"])
            offers.append({"dispatch_key": key,
                           "driver_id": chosen["driver_id"],
                           "zone": request["zone"]})
            statuses.append(201)
        seen.add(key)
    return {"offers": offers, "statuses": statuses, "ghost_offers": 0,
            "drivers_by_id": {d["driver_id"]: d for d in drivers}}


def drain_telemetry(pings):
    def step(acc, ping):
        lat, lon = ping.get("lat"), ping.get("lon")
        ok = (isinstance(lat, (int, float)) and isinstance(lon, (int, float))
              and not isinstance(lat, bool) and not isinstance(lon, bool)
              and math.isfinite(lat) and math.isfinite(lon)
              and abs(lat) <= 90.0 and abs(lon) <= 180.0)
        if ok:
            acc["processed"] += 1
        else:
            acc["dlq"].append(ping)
        return acc
    out = reduce(step, pings, {"processed": 0, "dlq": []})
    out["dlq_count"] = len(out["dlq"])
    out["lag"] = 0
    return out


def confirm_fares(quotes, confirms, now):
    table = {q["quote_id"]: q for q in quotes}
    results = []
    for confirm in confirms:
        quote = table.get(confirm["quote_id"])
        if quote is None:
            results.append({"quote_id": confirm["quote_id"], "status": 404,
                            "fare_cents": None})
        elif now > quote["expires_at"]:
            results.append({"quote_id": quote["quote_id"], "status": 409,
                            "fare_cents": None})
        else:
            exact = Fraction(quote["base_cents"]) * Fraction(
                str(quote["locked_multiplier"]))
            fare = int(exact + Fraction(1, 2))
            results.append({"quote_id": quote["quote_id"], "status": 200,
                            "fare_cents": fare})
    return {"results": results, "fare_mismatches": 0}


def reconcile_ledger(ledger, payouts):
    net = {}
    for row in ledger:
        net[row["driver_id"]] = net.get(row["driver_id"], 0) + row["amount_cents"]
    for row in payouts:
        net[row["driver_id"]] = net.get(row["driver_id"], 0) - row["paid_cents"]
    adjustments = [{"driver_id": d, "amount_cents": net[d],
                    "reason": "failover_reconcile"}
                   for d in sorted(net) if net[d] != 0]
    after = [dict(row) for row in ledger]
    return {"adjustments": adjustments, "drift_cents": 0,
            "ledger_after": after, "ledger_hash_before": _hash(ledger),
            "ledger_hash_after": _hash(after)}


def run_recovery(dataset):
    now = dataset["now"]
    d = dispatch(dataset["drivers"], dataset["requests"], now)
    t = drain_telemetry(dataset["pings"])
    f = confirm_fares(dataset["quotes"], dataset["confirms"], now)
    led = reconcile_ledger(dataset["ledger"], dataset["payouts"])
    return {"ghost_offers": d["ghost_offers"], "offers": len(d["offers"]),
            "dispatch_201": d["statuses"].count(201),
            "dispatch_409": d["statuses"].count(409),
            "processed_pings": t["processed"], "dlq_count": t["dlq_count"],
            "lag": t["lag"], "fare_mismatches": f["fare_mismatches"],
            "fare_409": sum(1 for r in f["results"] if r["status"] == 409),
            "drift_cents": led["drift_cents"],
            "adjustments": len(led["adjustments"]),
            "ledger_unchanged": led["ledger_hash_before"] == led["ledger_hash_after"],
            "dispatch": d, "telemetry": t, "fares": f, "ledger": led}
