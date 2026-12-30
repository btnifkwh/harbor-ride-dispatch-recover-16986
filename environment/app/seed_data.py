"""Deterministic synthetic incident dataset builder.

The dataset is generated from a seed with a small linear
congruential generator so every clean checkout replays the
identical incident: drivers across sixteen zones, a sixteen
way retry storm plus ordinary requests, valid GPS pings
interleaved with corrupt ones, fare quotes with surge
rollovers and expiries, and ledger trips with drifted payouts.
No real rider, driver or trip data exists anywhere in the
package, and other seeds produce other shapes for replay.
"""

SEED = 416986
NOW = 1767225600
ZONE_COUNT = 16


class _Generator:
    """Deterministic integer generator with a fixed modulus."""

    def __init__(self, seed):
        self._state = (seed * 2654435761) % 2147483648 or 1

    def next_int(self, bound):
        self._state = (1103515245 * self._state + 12345) % 2147483648
        return self._state % bound

    def randint(self, low, high):
        return low + self.next_int(high - low + 1)

    def uniform(self, low, high):
        fraction = self.next_int(1000000) / 1000000.0
        return round(low + fraction * (high - low), 6)


def _drivers(rng, zones):
    drivers = []
    for i in range(220):
        zone = zones[i % ZONE_COUNT]
        if i % 11 == 0:
            status, age = "offline", rng.randint(5, 20)
        elif i % 7 == 0:
            status, age = "online", rng.randint(120, 900)
        else:
            status, age = "online", rng.randint(0, 25)
        drivers.append({"driver_id": "drv-%03d" % i, "status": status,
                        "zone": zone, "last_heartbeat": NOW - age})
    drivers[0].update({"status": "offline", "zone": "zone-00",
                       "last_heartbeat": NOW - 600})
    return drivers


def _requests(zones):
    requests = [{"dispatch_key": "req-storm-1", "zone": "zone-00",
                 "rider_id": "rider-synthetic-1"} for _ in range(16)]
    requests += [{"dispatch_key": "req-%02d" % i,
                  "zone": zones[i % ZONE_COUNT],
                  "rider_id": "rider-synthetic-%d" % i}
                 for i in range(24)]
    return requests


def _pings(rng):
    pings = []
    for i in range(3200):
        pings.append({"ping_id": "ping-%04d" % i,
                      "driver_id": "drv-%03d" % (i % 220),
                      "lat": rng.uniform(-55.0, 70.0),
                      "lon": rng.uniform(-170.0, 170.0),
                      "ts": NOW - 3600 + i})
    kinds = ["nan", "inf", "lat_range", "lon_range", "missing", "text"]
    poison = []
    for i in range(38):
        kind = kinds[i % len(kinds)]
        row = {"ping_id": "poison-%02d" % i,
               "driver_id": "drv-%03d" % (i % 220),
               "lat": 31.2, "lon": 121.5, "ts": NOW - 3500 + i,
               "kind": kind}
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
    return pings


def _quotes():
    quotes, confirms = [], []
    for i in range(40):
        locked = [1.0, 1.25, 1.5, 1.8, 2.0][i % 5]
        current = [1.5, 1.0, 2.0, 1.25, 1.8][i % 5]
        expired = (i % 8 == 7)
        quotes.append({"quote_id": "quote-%02d" % i,
                       "base_cents": 900 + 37 * i,
                       "locked_multiplier": locked,
                       "current_multiplier": current,
                       "expires_at": NOW - 10 if expired else NOW + 300})
        confirms.append({"quote_id": "quote-%02d" % i})
    return quotes, confirms


def _ledger():
    ledger, payouts = [], []
    for i in range(60):
        ledger.append({"trip_id": "trip-%03d" % i,
                       "driver_id": "drv-%03d" % (i % 30),
                       "amount_cents": 1200 + 53 * i})
    totals = {}
    for row in ledger:
        totals[row["driver_id"]] = totals.get(row["driver_id"], 0) \
            + row["amount_cents"]
    for j, driver_id in enumerate(sorted(totals)):
        drift = [0, -450, 275, 0, 990, -120][j % 6]
        payouts.append({"driver_id": driver_id,
                        "paid_cents": totals[driver_id] + drift})
    return ledger, payouts


def build_dataset(seed=SEED):
    """Build the full synthetic incident for one seed."""
    rng = _Generator(seed)
    zones = ["zone-%02d" % i for i in range(ZONE_COUNT)]
    quotes, confirms = _quotes()
    ledger, payouts = _ledger()
    return {"now": NOW, "drivers": _drivers(rng, zones),
            "requests": _requests(zones), "pings": _pings(rng),
            "quotes": quotes, "confirms": confirms,
            "ledger": ledger, "payouts": payouts}


def dataset_profile(dataset):
    """Section sizes and clock for replay banners."""
    profile = {name: len(dataset[name]) for name in
               ("drivers", "requests", "pings", "quotes", "ledger")}
    profile["now"] = dataset["now"]
    return profile


def dataset_digest(seed=SEED):
    """Digest of the generated dataset with non finite values named."""
    import math

    from . import audit_trail

    def clean(obj):
        if isinstance(obj, float) and not math.isfinite(obj):
            return str(obj)
        if isinstance(obj, dict):
            return {key: clean(value) for key, value in obj.items()}
        if isinstance(obj, list):
            return [clean(value) for value in obj]
        return obj

    return audit_trail.digest_payload(clean(build_dataset(seed)))
