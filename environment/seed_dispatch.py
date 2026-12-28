"""Deterministic synthetic incident dataset, seed 416986.

No real rider, driver or trip data. Every value is generated from the
seed below so two clean builds hash identically and the incident can be
replayed byte for byte in an offline container.
"""
import hashlib
import json
import math
import random

SEED = 416986
NOW = 1767225600


def build_dataset(seed=SEED):
    rng = random.Random(seed)
    zones = ["zone-%02d" % i for i in range(16)]
    drivers = []
    for i in range(220):
        zone = zones[i % 16]
        if i % 11 == 0:
            status, age = "offline", rng.randint(5, 20)
        elif i % 7 == 0:
            status, age = "online", rng.randint(120, 900)
        else:
            status, age = "online", rng.randint(0, 25)
        drivers.append({"driver_id": "drv-%03d" % i, "status": status,
                        "zone": zone, "last_heartbeat": NOW - age})
    # Guarantee the parallel retry storm targets a zone whose first
    # sorted driver is a ghost in the legacy path.
    drivers[0].update({"status": "offline", "zone": "zone-00",
                       "last_heartbeat": NOW - 600})
    requests = [{"dispatch_key": "req-storm-1", "zone": "zone-00",
                 "rider_id": "rider-synthetic-1"} for _ in range(16)]
    requests += [{"dispatch_key": "req-%02d" % i, "zone": zones[i % 16],
                  "rider_id": "rider-synthetic-%d" % i} for i in range(24)]
    pings = []
    for i in range(3200):
        pings.append({"ping_id": "ping-%04d" % i, "driver_id": "drv-%03d" % (i % 220),
                      "lat": round(rng.uniform(-55.0, 70.0), 6),
                      "lon": round(rng.uniform(-170.0, 170.0), 6),
                      "ts": NOW - 3600 + i})
    poison = []
    kinds = ["nan", "inf", "lat_range", "lon_range", "missing", "text"]
    for i in range(38):
        kind = kinds[i % len(kinds)]
        row = {"ping_id": "poison-%02d" % i, "driver_id": "drv-%03d" % (i % 220),
               "lat": 31.2, "lon": 121.5, "ts": NOW - 3500 + i, "kind": kind}
        if kind == "nan":
            row["lat"] = float("nan")
        elif kind == "inf":
            row["lon"] = float("inf")
        elif kind == "lat_range":
            row["lat"] = 91.0 + i
        elif kind == "lon_range":
            row["lon"] = -181.0 - i
        elif kind == "missing":
            row["lat"] = None
        else:
            row["lon"] = "east"
        poison.append(row)
    for i, row in enumerate(poison):
        pings.insert(40 + i * 80, row)
    quotes, confirms = [], []
    for i in range(40):
        locked = [1.0, 1.25, 1.5, 1.8, 2.0][i % 5]
        current = [1.5, 1.0, 2.0, 1.25, 1.8][i % 5]
        expired = (i % 8 == 7)
        quotes.append({"quote_id": "quote-%02d" % i, "base_cents": 900 + 37 * i,
                       "locked_multiplier": locked, "current_multiplier": current,
                       "expires_at": NOW - 10 if expired else NOW + 300})
        confirms.append({"quote_id": "quote-%02d" % i})
    ledger, payouts = [], []
    for i in range(60):
        ledger.append({"trip_id": "trip-%03d" % i,
                       "driver_id": "drv-%03d" % (i % 30),
                       "amount_cents": 1200 + 53 * i})
    totals = {}
    for row in ledger:
        totals[row["driver_id"]] = totals.get(row["driver_id"], 0) + row["amount_cents"]
    for j, driver_id in enumerate(sorted(totals)):
        drift = [0, -450, 275, 0, 990, -120][j % 6]
        payouts.append({"driver_id": driver_id,
                        "paid_cents": totals[driver_id] + drift})
    return {"now": NOW, "drivers": drivers, "requests": requests,
            "pings": pings, "quotes": quotes, "confirms": confirms,
            "ledger": ledger, "payouts": payouts}


def dataset_hash(seed=SEED):
    data = build_dataset(seed)
    def clean(obj):
        if isinstance(obj, float) and not math.isfinite(obj):
            return str(obj)
        if isinstance(obj, dict):
            return {k: clean(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [clean(v) for v in obj]
        return obj
    raw = json.dumps(clean(data), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


if __name__ == "__main__":
    print(dataset_hash())
