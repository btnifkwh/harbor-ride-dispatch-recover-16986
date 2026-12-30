"""Live integration checks against real Postgres, Redis and HTTP.

This suite runs when REQUIRE_LIVE_INFRA=1 or PGHOST is present,
which is how the compose verify service invokes it.  It talks
to the database through the native pg8000 driver, to the cache
through the native redis client, and to the HTTP service
through urllib.request over real TCP, then cross checks that
all three agree with the recovery result.  Offline runs skip
it; a required live run with missing configuration fails.
"""
import json
import os
import sys
import unittest
import urllib.request

ROOT = os.path.join(os.path.dirname(__file__), "..")
ENV_DIR = os.path.join(ROOT, "environment")
sys.path.insert(0, ENV_DIR)

LIVE_REQUIRED = os.environ.get("REQUIRE_LIVE_INFRA") == "1"
LIVE_CONFIGURED = "PGHOST" in os.environ

NOW = 1767225600
DATASET = {
    "now": NOW,
    "drivers": [
        {"driver_id": "live-drv-ghost", "status": "offline",
         "zone": "live-zone", "last_heartbeat": NOW - 5},
        {"driver_id": "live-drv-a", "status": "online",
         "zone": "live-zone", "last_heartbeat": NOW - 5},
        {"driver_id": "live-drv-b", "status": "online",
         "zone": "live-zone", "last_heartbeat": NOW - 10},
    ],
    "requests": [
        {"dispatch_key": "live-req-1", "zone": "live-zone",
         "rider_id": "live-rider-1"},
        {"dispatch_key": "live-req-1", "zone": "live-zone",
         "rider_id": "live-rider-1"},
        {"dispatch_key": "live-req-2", "zone": "live-zone",
         "rider_id": "live-rider-2"},
    ],
    "pings": [
        {"ping_id": "live-ping-1", "driver_id": "live-drv-a",
         "lat": 31.2, "lon": 121.5, "ts": NOW - 60},
        {"ping_id": "live-ping-bad", "driver_id": "live-drv-a",
         "lat": None, "lon": 121.5, "ts": NOW - 59},
        {"ping_id": "live-ping-2", "driver_id": "live-drv-b",
         "lat": 90.0, "lon": 180.0, "ts": NOW - 58},
    ],
    "quotes": [
        {"quote_id": "live-quote-1", "base_cents": 1000,
         "locked_multiplier": 1.5, "current_multiplier": 2.0,
         "expires_at": NOW + 300},
        {"quote_id": "live-quote-2", "base_cents": 800,
         "locked_multiplier": 1.25, "current_multiplier": 1.0,
         "expires_at": NOW - 1},
    ],
    "confirms": [{"quote_id": "live-quote-1"},
                 {"quote_id": "live-quote-2"}],
    "ledger": [
        {"trip_id": "live-trip-1", "driver_id": "live-drv-a",
         "amount_cents": 1500},
        {"trip_id": "live-trip-2", "driver_id": "live-drv-b",
         "amount_cents": 2000},
    ],
    "payouts": [
        {"driver_id": "live-drv-a", "paid_cents": 1200},
        {"driver_id": "live-drv-b", "paid_cents": 2600},
    ],
}
EXPECTED_SUMMARY = {
    "ghost_offers": 0, "offers": 2, "dispatch_201": 2,
    "dispatch_409": 1, "processed_pings": 2, "dlq_count": 1,
    "lag": 0, "fare_mismatches": 0, "fare_409": 1,
    "drift_cents": 0, "adjustments": 2, "ledger_unchanged": True,
}


def http_json(method, url, payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method,
                                     headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, json.loads(response.read())


@unittest.skipUnless(LIVE_REQUIRED or LIVE_CONFIGURED,
                     "live infrastructure not configured")
class LiveIntegrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if LIVE_REQUIRED:
            for name in ("PGHOST", "REDIS_HOST", "API_BASE_URL"):
                if name not in os.environ:
                    raise AssertionError(
                        "REQUIRE_LIVE_INFRA=1 but %s is missing" % name)
        import pg8000.dbapi
        import redis

        cls.pg8000 = pg8000
        cls.redis_module = redis

    def pg_connection(self):
        kwargs = {
            "host": os.environ["PGHOST"],
            "port": int(os.environ.get("PGPORT", "5432")),
            "database": os.environ.get("PGDATABASE", "harbor_dispatch"),
            "user": os.environ.get("PGUSER", "harbor"),
            "timeout": 5,
        }
        if os.environ.get("PGPASSWORD"):
            kwargs["password"] = os.environ["PGPASSWORD"]
        return self.pg8000.dbapi.connect(**kwargs)

    def redis_client(self):
        return self.redis_module.Redis(
            host=os.environ["REDIS_HOST"],
            port=int(os.environ.get("REDIS_PORT", "6379")),
            decode_responses=True,
            socket_connect_timeout=5, socket_timeout=5)

    def test_live_postgres_redis_http_end_to_end(self):
        from app import recovery, server

        api_base = os.environ["API_BASE_URL"].rstrip("/")
        status, health = http_json("GET", api_base + "/health")
        self.assertEqual(status, 200)
        self.assertEqual(health["status"], "ok")
        self.assertTrue(health["postgres"])
        self.assertTrue(health["redis"])

        status, payload = http_json("POST", api_base + "/recovery",
                                    {"dataset": DATASET})
        self.assertEqual(status, 200)
        self.assertEqual(payload["summary"], EXPECTED_SUMMARY)
        self.assertIsNotNone(payload["persisted"])
        self.assertTrue(payload["cached"]["live"])
        self.assertTrue(payload["cached"]["summary_roundtrip"])

        client = self.redis_client()
        try:
            self.assertTrue(client.ping())
            commands_before = client.info("stats")[
                "total_commands_processed"]
        finally:
            client.close()

        httpd = recovery.make_http_server("127.0.0.1", 0)
        thread = server.run_in_thread(httpd)
        base = "http://127.0.0.1:%d" % httpd.server_address[1]
        try:
            status, health = http_json("GET", base + "/health")
            self.assertEqual(status, 200)
            self.assertTrue(health["postgres"])
            self.assertTrue(health["redis"])
            for _attempt in range(2):
                status, payload = http_json(
                    "POST", base + "/recovery", {"dataset": DATASET})
                self.assertEqual(status, 200)
                self.assertEqual(payload["summary"], EXPECTED_SUMMARY)
                self.assertEqual(
                    {row["dispatch_key"] for row in payload["offers"]},
                    {"live-req-1", "live-req-2"})
                self.assertEqual(payload["dlq_ids"], ["live-ping-bad"])
                self.assertEqual(
                    {row["driver_id"]: row["amount_cents"]
                     for row in payload["adjustments"]},
                    {"live-drv-a": 300, "live-drv-b": -600})
                self.assertIsNotNone(payload["persisted"])
                self.assertTrue(payload["cached"]["live"])
                self.assertTrue(payload["cached"]["summary_roundtrip"])
                self.assertTrue(payload["cached"]["scratch_roundtrip"])
            status, summary = http_json("GET", base + "/summary")
            self.assertEqual(status, 200)
            self.assertEqual(summary["summary"], EXPECTED_SUMMARY)
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)

        connection = self.pg_connection()
        try:
            cursor = connection.cursor()
            try:
                cursor.execute("SELECT 1")
                self.assertEqual(cursor.fetchone()[0], 1)
                cursor.execute(
                    "SELECT driver_id FROM dispatch_offers "
                    "WHERE dispatch_key = %s", ("live-req-1",))
                self.assertEqual(cursor.fetchone()[0], "live-drv-a")
                cursor.execute(
                    "SELECT COUNT(*) FROM dispatch_offers "
                    "WHERE dispatch_key IN (%s, %s)",
                    ("live-req-1", "live-req-2"))
                self.assertEqual(cursor.fetchone()[0], 2)
                cursor.execute(
                    "SELECT reason FROM telemetry_dlq "
                    "WHERE ping_id = %s", ("live-ping-bad",))
                self.assertEqual(cursor.fetchone()[0],
                                 "missing_coordinate")
                cursor.execute(
                    "SELECT status, fare_cents FROM "
                    "fare_confirmations WHERE quote_id = %s",
                    ("live-quote-1",))
                self.assertEqual(tuple(cursor.fetchone()), (200, 1500))
                cursor.execute(
                    "SELECT status, fare_cents FROM "
                    "fare_confirmations WHERE quote_id = %s",
                    ("live-quote-2",))
                self.assertEqual(tuple(cursor.fetchone()), (409, None))
                cursor.execute(
                    "SELECT amount_cents FROM trip_ledger "
                    "WHERE trip_id = %s", ("live-trip-1",))
                self.assertEqual(cursor.fetchone()[0], 1500)
                cursor.execute(
                    "SELECT amount_cents FROM earnings_adjustments "
                    "WHERE driver_id = %s AND reason = %s",
                    ("live-drv-a", "failover_reconcile"))
                self.assertEqual(cursor.fetchone()[0], 300)
                cursor.execute(
                    "SELECT ghost_offers, lag, fare_mismatches, "
                    "drift_cents, payload FROM recovery_snapshots "
                    "WHERE snapshot_key = %s", ("latest",))
                row = cursor.fetchone()
                self.assertEqual(tuple(row[:4]), (0, 0, 0, 0))
                self.assertEqual(json.loads(row[4]), EXPECTED_SUMMARY)
                cursor.execute(
                    "SELECT column_name, data_type FROM "
                    "information_schema.columns WHERE "
                    "table_name = 'trip_ledger'")
                columns = dict(cursor.fetchall())
                self.assertEqual(columns["amount_cents"], "bigint")
                cursor.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public'")
                tables = {row[0] for row in cursor.fetchall()}
                for table in ("drivers", "dispatch_offers",
                              "telemetry_dlq", "fare_quotes",
                              "fare_confirmations", "trip_ledger",
                              "driver_payouts",
                              "earnings_adjustments",
                              "recovery_snapshots"):
                    self.assertIn(table, tables)
            finally:
                cursor.close()
        finally:
            connection.close()

        client = self.redis_client()
        try:
            self.assertTrue(client.ping())
            summary_text = client.get("harbor:recovery:summary")
            self.assertIsNotNone(summary_text)
            self.assertEqual(json.loads(summary_text), EXPECTED_SUMMARY)
            ttl = client.ttl("harbor:recovery:summary")
            self.assertGreater(ttl, 0)
            self.assertLessEqual(ttl, 3600)
            self.assertEqual(
                client.smembers("harbor:recovery:offer_keys"),
                {"live-req-1", "live-req-2"})
            self.assertGreater(
                client.ttl("harbor:recovery:offer_keys"), 0)
            self.assertEqual(
                client.smembers("harbor:recovery:dlq_ids"),
                {"live-ping-bad"})
            self.assertTrue(client.setex("harbor:probe", 60, "x"))
            self.assertEqual(client.get("harbor:probe"), "x")
            self.assertEqual(client.delete("harbor:probe"), 1)
            commands_after = client.info("stats")[
                "total_commands_processed"]
            self.assertGreater(commands_after, commands_before)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
