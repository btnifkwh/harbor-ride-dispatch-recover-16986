"""Behavioural grader for the dispatch recovery incident.

Every assertion is on observable behaviour: statuses, counts, money in
integer cents and ledger hashes. No test reads the implementation, so
any correct recovery path passes and any partial fix fails somewhere.
Runs under stdlib unittest offline and under pytest in the container.
"""
import copy
import math
import unittest

from environment.app.recovery import (
    HEARTBEAT_TTL_S, confirm_fares, dispatch, drain_telemetry,
    reconcile_ledger, run_recovery)
from environment.seed_dispatch import build_dataset

NOW = 1767225600


def driver(did, status="online", zone="z1", age=5):
    return {"driver_id": did, "status": status, "zone": zone,
            "last_heartbeat": NOW - age}


def req(key, zone="z1"):
    return {"dispatch_key": key, "zone": zone, "rider_id": "r-" + key}


class DispatchTests(unittest.TestCase):
    def test_parallel_retry_storm_offers_once(self):
        drivers = [driver("drv-a"), driver("drv-b"), driver("drv-c")]
        out = dispatch(drivers, [req("k1")] * 16, NOW)
        self.assertEqual(out["statuses"].count(201), 1)
        self.assertEqual(out["statuses"].count(409), 15)
        self.assertEqual(len(out["offers"]), 1)
        self.assertEqual(out["ghost_offers"], 0)

    def test_offline_driver_never_offered(self):
        drivers = [driver("drv-a", status="offline", age=1), driver("drv-b")]
        out = dispatch(drivers, [req("k1")], NOW)
        self.assertEqual(out["offers"][0]["driver_id"], "drv-b")
        self.assertEqual(out["ghost_offers"], 0)

    def test_stale_heartbeat_is_ghost_and_excluded(self):
        drivers = [driver("drv-a", age=HEARTBEAT_TTL_S + 1), driver("drv-b", age=2)]
        out = dispatch(drivers, [req("k1")], NOW)
        self.assertEqual(out["offers"][0]["driver_id"], "drv-b")

    def test_heartbeat_exactly_at_ttl_still_fresh(self):
        out = dispatch([driver("drv-a", age=HEARTBEAT_TTL_S)], [req("k1")], NOW)
        self.assertEqual(out["statuses"], [201])

    def test_ttl_is_thirty_seconds_absolute(self):
        self.assertEqual(HEARTBEAT_TTL_S, 30)
        fresh = dispatch([driver("drv-a", age=29)], [req("k1")], NOW)
        stale = dispatch([driver("drv-a", age=31)], [req("k1")], NOW)
        self.assertEqual(fresh["statuses"], [201])
        self.assertEqual(stale["statuses"], [409])

    def test_future_heartbeat_counts_as_fresh(self):
        out = dispatch([driver("drv-a", age=-120)], [req("k1")], NOW)
        self.assertEqual(out["statuses"], [201])
        self.assertEqual(out["ghost_offers"], 0)

    def test_zone_must_match(self):
        drivers = [driver("drv-a", zone="z2"), driver("drv-b", zone="z1")]
        out = dispatch(drivers, [req("k1", zone="z1")], NOW)
        self.assertEqual(out["offers"][0]["driver_id"], "drv-b")

    def test_no_eligible_driver_is_conflict_not_ghost(self):
        drivers = [driver("drv-a", status="offline"), driver("drv-b", age=9999)]
        out = dispatch(drivers, [req("k1")], NOW)
        self.assertEqual(out["statuses"], [409])
        self.assertEqual(out["offers"], [])
        self.assertEqual(out["ghost_offers"], 0)

    def test_distinct_keys_get_distinct_drivers(self):
        drivers = [driver("drv-a"), driver("drv-b"), driver("drv-c")]
        out = dispatch(drivers, [req("k1"), req("k2"), req("k3")], NOW)
        offered = [o["driver_id"] for o in out["offers"]]
        self.assertEqual(len(set(offered)), 3)
        self.assertEqual(out["statuses"], [201, 201, 201])

    def test_driver_not_reused_when_pool_exhausted(self):
        out = dispatch([driver("drv-a")], [req("k1"), req("k2")], NOW)
        self.assertEqual(out["statuses"], [201, 409])

    def test_duplicate_key_after_conflict_stays_conflict(self):
        out = dispatch([], [req("k1"), req("k1")], NOW)
        self.assertEqual(out["statuses"], [409, 409])


class TelemetryTests(unittest.TestCase):
    def ping(self, pid, lat=31.2, lon=121.5):
        return {"ping_id": pid, "driver_id": "drv-a", "lat": lat, "lon": lon}

    def test_poison_pill_quarantined_and_drain_continues(self):
        pings = [self.ping("p1"), self.ping("bad", lat=float("nan")),
                 self.ping("p2"), self.ping("p3")]
        out = drain_telemetry(pings)
        self.assertEqual(out["processed"], 3)
        self.assertEqual(out["dlq_count"], 1)
        self.assertEqual(out["dlq"][0]["ping_id"], "bad")
        self.assertEqual(out["lag"], 0)

    def test_every_corrupt_shape_lands_in_dlq(self):
        pings = [self.ping("ok"),
                 self.ping("nan", lat=float("nan")),
                 self.ping("inf", lon=float("inf")),
                 self.ping("ninf", lat=float("-inf")),
                 self.ping("lat_hi", lat=90.0001),
                 self.ping("lat_lo", lat=-90.0001),
                 self.ping("lon_hi", lon=180.0001),
                 self.ping("lon_lo", lon=-180.0001),
                 self.ping("none", lat=None),
                 self.ping("text", lon="east"),
                 self.ping("bool", lat=True)]
        out = drain_telemetry(pings)
        self.assertEqual(out["processed"], 1)
        self.assertEqual(out["dlq_count"], 10)
        self.assertEqual(out["lag"], 0)
        self.assertEqual([p["ping_id"] for p in out["dlq"]],
                         ["nan", "inf", "ninf", "lat_hi", "lat_lo", "lon_hi",
                          "lon_lo", "none", "text", "bool"])

    def test_coordinate_boundaries_are_valid(self):
        pings = [self.ping("a", lat=90.0, lon=180.0),
                 self.ping("b", lat=-90.0, lon=-180.0),
                 self.ping("c", lat=0, lon=0)]
        out = drain_telemetry(pings)
        self.assertEqual(out["processed"], 3)
        self.assertEqual(out["dlq_count"], 0)

    def test_empty_queue_lag_zero(self):
        out = drain_telemetry([])
        self.assertEqual((out["processed"], out["dlq_count"], out["lag"]), (0, 0, 0))

    def test_all_poison_still_lag_zero(self):
        out = drain_telemetry([self.ping("x", lat=float("nan"))] * 5)
        self.assertEqual((out["processed"], out["dlq_count"], out["lag"]), (0, 5, 0))


class FareTests(unittest.TestCase):
    def quote(self, qid="q1", base=1000, locked=1.5, current=2.0, expires=NOW + 300):
        return {"quote_id": qid, "base_cents": base, "locked_multiplier": locked,
                "current_multiplier": current, "expires_at": expires}

    def test_confirm_uses_locked_not_current_multiplier(self):
        out = confirm_fares([self.quote()], [{"quote_id": "q1"}], NOW)
        self.assertEqual(out["results"][0]["status"], 200)
        self.assertEqual(out["results"][0]["fare_cents"], 1500)
        self.assertEqual(out["fare_mismatches"], 0)

    def test_rollover_downward_still_locked(self):
        q = self.quote(locked=2.0, current=1.0)
        out = confirm_fares([q], [{"quote_id": "q1"}], NOW)
        self.assertEqual(out["results"][0]["fare_cents"], 2000)

    def test_expired_quote_rejected(self):
        q = self.quote(expires=NOW - 1)
        out = confirm_fares([q], [{"quote_id": "q1"}], NOW)
        self.assertEqual(out["results"][0]["status"], 409)
        self.assertIsNone(out["results"][0]["fare_cents"])

    def test_quote_at_expiry_instant_still_valid(self):
        q = self.quote(expires=NOW)
        out = confirm_fares([q], [{"quote_id": "q1"}], NOW)
        self.assertEqual(out["results"][0]["status"], 200)

    def test_unknown_quote_is_404(self):
        out = confirm_fares([], [{"quote_id": "nope"}], NOW)
        self.assertEqual(out["results"][0]["status"], 404)

    def test_half_cent_rounds_up(self):
        q = self.quote(base=105, locked=1.5, current=1.5)
        out = confirm_fares([q], [{"quote_id": "q1"}], NOW)
        self.assertEqual(out["results"][0]["fare_cents"], 158)

    def test_fractional_multiplier_exact_cents(self):
        q = self.quote(base=1234, locked=1.25, current=1.0)
        out = confirm_fares([q], [{"quote_id": "q1"}], NOW)
        self.assertEqual(out["results"][0]["fare_cents"], 1543)


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.ledger = [{"trip_id": "t1", "driver_id": "drv-a", "amount_cents": 1000},
                       {"trip_id": "t2", "driver_id": "drv-a", "amount_cents": 500},
                       {"trip_id": "t3", "driver_id": "drv-b", "amount_cents": 2000}]

    def test_underpayment_closed_by_append_only_adjustment(self):
        payouts = [{"driver_id": "drv-a", "paid_cents": 1200},
                   {"driver_id": "drv-b", "paid_cents": 2000}]
        out = reconcile_ledger(self.ledger, payouts)
        self.assertEqual(out["drift_cents"], 0)
        self.assertEqual(out["adjustments"],
                         [{"driver_id": "drv-a", "amount_cents": 300,
                           "reason": "failover_reconcile"}])
        self.assertEqual(out["ledger_after"], self.ledger)
        self.assertEqual(out["ledger_hash_before"], out["ledger_hash_after"])

    def test_overpayment_clawed_back_by_negative_adjustment(self):
        payouts = [{"driver_id": "drv-a", "paid_cents": 1500},
                   {"driver_id": "drv-b", "paid_cents": 2600}]
        out = reconcile_ledger(self.ledger, payouts)
        self.assertEqual(out["drift_cents"], 0)
        self.assertEqual(out["adjustments"][0]["amount_cents"], -600)
        self.assertEqual(out["ledger_after"], self.ledger)

    def test_balanced_books_need_no_adjustments(self):
        payouts = [{"driver_id": "drv-a", "paid_cents": 1500},
                   {"driver_id": "drv-b", "paid_cents": 2000}]
        out = reconcile_ledger(self.ledger, payouts)
        self.assertEqual(out["adjustments"], [])
        self.assertEqual(out["drift_cents"], 0)

    def test_unpaid_driver_and_ghost_payout_both_adjusted(self):
        payouts = [{"driver_id": "drv-z", "paid_cents": 700}]
        out = reconcile_ledger(self.ledger, payouts)
        by_driver = {a["driver_id"]: a["amount_cents"] for a in out["adjustments"]}
        self.assertEqual(by_driver, {"drv-a": 1500, "drv-b": 2000, "drv-z": -700})
        self.assertEqual(out["drift_cents"], 0)

    def test_input_ledger_never_mutated(self):
        original = copy.deepcopy(self.ledger)
        reconcile_ledger(self.ledger, [{"driver_id": "drv-a", "paid_cents": 1}])
        self.assertEqual(self.ledger, original)

    def test_empty_ledger_and_payouts(self):
        out = reconcile_ledger([], [])
        self.assertEqual(out["drift_cents"], 0)
        self.assertEqual(out["adjustments"], [])


class IncidentIntegrationTests(unittest.TestCase):
    def test_seeded_incident_recovers_to_all_slos(self):
        metrics = run_recovery(build_dataset())
        self.assertEqual(metrics["ghost_offers"], 0)
        self.assertEqual(metrics["processed_pings"], 3200)
        self.assertEqual(metrics["dlq_count"], 38)
        self.assertEqual(metrics["lag"], 0)
        self.assertEqual(metrics["fare_mismatches"], 0)
        self.assertEqual(metrics["fare_409"], 5)
        self.assertEqual(metrics["drift_cents"], 0)
        self.assertTrue(metrics["ledger_unchanged"])
        self.assertGreater(metrics["adjustments"], 0)

    def test_recovery_is_deterministic(self):
        first = run_recovery(build_dataset())
        second = run_recovery(build_dataset())
        keys = ("ghost_offers", "offers", "dispatch_201", "dispatch_409",
                "processed_pings", "dlq_count", "lag", "fare_mismatches",
                "drift_cents", "adjustments")
        self.assertEqual({k: first[k] for k in keys},
                         {k: second[k] for k in keys})

    def test_dataset_shape_matches_incident_brief(self):
        data = build_dataset()
        self.assertEqual(len(data["drivers"]), 220)
        self.assertEqual(len(data["pings"]), 3238)
        self.assertEqual(len(data["ledger"]), 60)


if __name__ == "__main__":
    unittest.main()
