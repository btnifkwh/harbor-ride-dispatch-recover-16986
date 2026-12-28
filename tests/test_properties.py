"""Seeded property tests: invariants over hundreds of random incidents."""
import copy
import math
import random
import unittest
from decimal import Decimal, ROUND_HALF_UP

from environment.app.recovery import (
    confirm_fares, dispatch, drain_telemetry, reconcile_ledger)

NOW = 1767225600


class PropertyTests(unittest.TestCase):
    def test_dispatch_invariants_randomised(self):
        rng = random.Random(20261228)
        for trial in range(200):
            drivers = [{"driver_id": "d%02d" % i,
                        "status": rng.choice(["online", "offline"]),
                        "zone": rng.choice(["z1", "z2"]),
                        "last_heartbeat": NOW - rng.choice([0, 10, 30, 31, 600])}
                       for i in range(rng.randint(0, 12))]
            requests = [{"dispatch_key": "k%d" % rng.randint(0, 4),
                         "zone": rng.choice(["z1", "z2"])}
                        for _ in range(rng.randint(0, 10))]
            out = dispatch(drivers, requests, NOW)
            self.assertEqual(out["ghost_offers"], 0)
            keys = [o["dispatch_key"] for o in out["offers"]]
            self.assertEqual(len(keys), len(set(keys)))
            offered = [o["driver_id"] for o in out["offers"]]
            self.assertEqual(len(offered), len(set(offered)))
            by_id = {d["driver_id"]: d for d in drivers}
            for offer in out["offers"]:
                d = by_id[offer["driver_id"]]
                self.assertEqual(d["status"], "online")
                self.assertLessEqual(NOW - d["last_heartbeat"], 30)
                self.assertEqual(d["zone"], offer["zone"])
            self.assertEqual(out["statuses"].count(201), len(out["offers"]))

    def test_telemetry_invariants_randomised(self):
        rng = random.Random(416986)
        for trial in range(200):
            pings, valid = [], 0
            for i in range(rng.randint(0, 60)):
                kind = rng.choice(["ok", "ok", "nan", "range", "none", "text"])
                ping = {"ping_id": "p%d" % i, "lat": rng.uniform(-90, 90),
                        "lon": rng.uniform(-180, 180)}
                if kind == "nan":
                    ping["lat"] = float("nan")
                elif kind == "range":
                    ping["lon"] = rng.choice([-999.0, 999.0])
                elif kind == "none":
                    ping["lat"] = None
                elif kind == "text":
                    ping["lon"] = "east"
                else:
                    valid += 1
                pings.append(ping)
            out = drain_telemetry(pings)
            self.assertEqual(out["processed"], valid)
            self.assertEqual(out["dlq_count"], len(pings) - valid)
            self.assertEqual(out["lag"], 0)

    def test_fare_invariants_randomised(self):
        rng = random.Random(777)
        for trial in range(200):
            quotes, confirms = [], []
            for i in range(rng.randint(1, 12)):
                quotes.append({"quote_id": "q%d" % i,
                               "base_cents": rng.randint(0, 5000),
                               "locked_multiplier": rng.choice([1.0, 1.25, 1.5, 1.8, 2.0]),
                               "current_multiplier": rng.choice([1.0, 1.5, 2.5]),
                               "expires_at": NOW + rng.choice([-5, 0, 300])})
                confirms.append({"quote_id": "q%d" % i})
            out = confirm_fares(quotes, confirms, NOW)
            self.assertEqual(out["fare_mismatches"], 0)
            for quote, result in zip(quotes, out["results"]):
                if NOW > quote["expires_at"]:
                    self.assertEqual(result["status"], 409)
                else:
                    expected = int((Decimal(quote["base_cents"])
                                    * Decimal(str(quote["locked_multiplier"]))).quantize(
                                        Decimal("1"), rounding=ROUND_HALF_UP))
                    self.assertEqual(result["fare_cents"], expected)

    def test_ledger_invariants_randomised(self):
        rng = random.Random(31337)
        for trial in range(200):
            ledger = [{"trip_id": "t%d" % i,
                       "driver_id": "d%d" % rng.randint(0, 5),
                       "amount_cents": rng.randint(0, 4000)}
                      for i in range(rng.randint(0, 30))]
            payouts = [{"driver_id": "d%d" % rng.randint(0, 6),
                        "paid_cents": rng.randint(0, 6000)}
                       for _ in range(rng.randint(0, 8))]
            original = copy.deepcopy(ledger)
            out = reconcile_ledger(ledger, payouts)
            self.assertEqual(ledger, original)
            self.assertEqual(out["ledger_after"], original)
            self.assertEqual(out["drift_cents"], 0)
            expected = {}
            for row in ledger:
                expected[row["driver_id"]] = expected.get(row["driver_id"], 0) + row["amount_cents"]
            paid = {}
            for row in payouts:
                paid[row["driver_id"]] = paid.get(row["driver_id"], 0) + row["paid_cents"]
            adjusted = dict(paid)
            for adj in out["adjustments"]:
                adjusted[adj["driver_id"]] = adjusted.get(adj["driver_id"], 0) + adj["amount_cents"]
            for driver_id in set(expected) | set(paid):
                self.assertEqual(adjusted.get(driver_id, 0), expected.get(driver_id, 0))


if __name__ == "__main__":
    unittest.main()
