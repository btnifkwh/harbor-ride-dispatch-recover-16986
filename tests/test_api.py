"""API surface tests, including a real threaded retry storm."""
import http.client
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer

from environment.app.server import DispatchService, _Handler, handle_request

NOW = 1767225600
DRIVERS = [{"driver_id": "drv-a", "status": "offline", "zone": "z1",
            "last_heartbeat": NOW - 5},
           {"driver_id": "drv-b", "status": "online", "zone": "z1",
            "last_heartbeat": NOW - 5},
           {"driver_id": "drv-c", "status": "online", "zone": "z1",
            "last_heartbeat": NOW - 900}]


class ApiTests(unittest.TestCase):
    def test_health(self):
        status, body = handle_request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(body["status"], "ok")

    def test_dispatch_skips_ghost_drivers(self):
        service = DispatchService()
        status, body = service.post_dispatch(
            DRIVERS, {"dispatch_key": "k1", "zone": "z1"}, NOW)
        self.assertEqual(status, 201)
        self.assertEqual(body["driver_id"], "drv-b")
        status, _ = service.post_dispatch(
            DRIVERS, {"dispatch_key": "k1", "zone": "z1"}, NOW)
        self.assertEqual(status, 409)

    def test_threaded_retry_storm_creates_one_offer(self):
        service = DispatchService()
        request = {"dispatch_key": "storm", "zone": "z1"}
        with ThreadPoolExecutor(max_workers=16) as pool:
            results = list(pool.map(
                lambda _: service.post_dispatch(DRIVERS, request, NOW)[0],
                range(16)))
        self.assertEqual(results.count(201), 1)
        self.assertEqual(results.count(409), 15)

    def test_telemetry_fare_and_reconcile_routes(self):
        status, body = handle_request("POST", "/api/v1/telemetry/drain", {
            "pings": [{"ping_id": "p1", "lat": 10.0, "lon": 20.0},
                      {"ping_id": "bad", "lat": None, "lon": 20.0}]})
        self.assertEqual((status, body["processed"], body["dlq_count"], body["lag"]),
                         (200, 1, 1, 0))
        status, body = handle_request("POST", "/api/v1/fares/confirm", {
            "quotes": [{"quote_id": "q1", "base_cents": 1000,
                        "locked_multiplier": 1.5, "current_multiplier": 2.0,
                        "expires_at": NOW + 60}],
            "confirms": [{"quote_id": "q1"}], "now": NOW})
        self.assertEqual(body["results"][0]["fare_cents"], 1500)
        status, body = handle_request("POST", "/api/v1/earnings/reconcile", {
            "ledger": [{"trip_id": "t1", "driver_id": "d1", "amount_cents": 900}],
            "payouts": [{"driver_id": "d1", "paid_cents": 400}]})
        self.assertEqual(body["drift_cents"], 0)
        self.assertTrue(body["ledger_unchanged"])
        self.assertEqual(body["adjustments"][0]["amount_cents"], 500)

    def test_unknown_route_404(self):
        status, _ = handle_request("POST", "/api/v1/nope", {})
        self.assertEqual(status, 404)

    def test_real_socket_round_trip(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection("127.0.0.1", server.server_port,
                                              timeout=5)
            conn.request("GET", "/health")
            resp = conn.getresponse()
            payload = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(resp.status, 200)
            self.assertEqual(payload["status"], "ok")
            conn.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
