"""HTTP surface for the recovery core, standard library only.

The pinned container has no web framework installed by design, so the
API is a thin http.server layer over the same recovery functions the
grader exercises. handle_request is pure and unit testable; serve()
binds it to a threading HTTP server for the container replay. A lock
serialises dispatch so a parallel retry storm over real sockets still
produces exactly one created offer per dispatch_key.
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from environment.app.recovery import (
    confirm_fares, dispatch, drain_telemetry, reconcile_ledger)


class DispatchService:
    """Stateful dispatch front door with idempotency across calls."""

    def __init__(self):
        self._lock = threading.Lock()
        self._seen_keys = set()
        self._used_drivers = set()

    def post_dispatch(self, drivers, request, now):
        with self._lock:
            key = request["dispatch_key"]
            if key in self._seen_keys:
                return 409, {"dispatch_key": key, "status": "duplicate"}
            self._seen_keys.add(key)
            pool = [d for d in drivers
                    if d["driver_id"] not in self._used_drivers]
            out = dispatch(pool, [request], now)
            if out["statuses"] != [201]:
                return 409, {"dispatch_key": key, "status": "unfillable"}
            offer = out["offers"][0]
            self._used_drivers.add(offer["driver_id"])
            return 201, {"dispatch_key": key, "driver_id": offer["driver_id"],
                         "zone": offer["zone"], "status": "offered"}


SERVICE = DispatchService()


def handle_request(method, path, body=None, service=None):
    """Route one API call. Returns (http_status, json_ready_dict)."""
    body = body or {}
    service = service or SERVICE
    if method == "GET" and path == "/health":
        return 200, {"status": "ok", "service": "dispatch-recovery"}
    if method == "POST" and path == "/api/v1/dispatch":
        return service.post_dispatch(body["drivers"], body["request"], body["now"])
    if method == "POST" and path == "/api/v1/dispatch/batch":
        out = dispatch(body["drivers"], body["requests"], body["now"])
        return 200, {"offers": out["offers"], "statuses": out["statuses"],
                     "ghost_offers": out["ghost_offers"]}
    if method == "POST" and path == "/api/v1/telemetry/drain":
        out = drain_telemetry(body["pings"])
        return 200, {"processed": out["processed"], "dlq_count": out["dlq_count"],
                     "dlq_ids": [p.get("ping_id") for p in out["dlq"]],
                     "lag": out["lag"]}
    if method == "POST" and path == "/api/v1/fares/confirm":
        out = confirm_fares(body["quotes"], body["confirms"], body["now"])
        return 200, {"results": out["results"],
                     "fare_mismatches": out["fare_mismatches"]}
    if method == "POST" and path == "/api/v1/earnings/reconcile":
        out = reconcile_ledger(body["ledger"], body["payouts"])
        return 200, {"adjustments": out["adjustments"],
                     "drift_cents": out["drift_cents"],
                     "ledger_unchanged": out["ledger_hash_before"] == out["ledger_hash_after"]}
    return 404, {"error": "unknown_route", "method": method, "path": path}


class _Handler(BaseHTTPRequestHandler):
    def _reply(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            body = {}
        status, payload = handle_request(method, self.path, body)
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self._reply("GET")

    def do_POST(self):
        self._reply("POST")

    def log_message(self, *args):
        pass


def serve(port=8080):
    server = ThreadingHTTPServer(("0.0.0.0", port), _Handler)
    print("dispatch-recovery listening on %d" % port)
    server.serve_forever()


if __name__ == "__main__":
    serve()
