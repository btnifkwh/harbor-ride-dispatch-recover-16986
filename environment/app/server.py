"""HTTP surface for the recovery service over real TCP.

The service is a ThreadingHTTPServer whose routes delegate to
the recovery stages through injected callbacks, so the exact
code under test in the batch replay is the code answering HTTP
requests.  The health route performs a real Postgres SELECT 1
and a real Redis PING when those services are configured.
A lock serialises the stateful dispatch front door so a
parallel retry storm creates exactly one offer per key.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import cache_store, config, pg_store, reporting

ROUTES = (
    ("GET", "/health"),
    ("GET", "/summary"),
    ("POST", "/recovery"),
    ("POST", "/api/v1/dispatch"),
    ("POST", "/api/v1/dispatch/batch"),
    ("POST", "/api/v1/telemetry/drain"),
    ("POST", "/api/v1/fares/confirm"),
    ("POST", "/api/v1/earnings/reconcile"),
)


def route_table():
    """Route inventory for operator review."""
    return [{"method": method, "path": path} for method, path in ROUTES]


def _stages():
    """Deferred stage import keeps the module graph acyclic."""
    from . import dispatch_api, earnings_reconciler, fare_lock
    from . import recovery, surge_worker

    return {
        "dispatch": dispatch_api.dispatch,
        "drain": surge_worker.drain_telemetry,
        "confirm": fare_lock.confirm_fares,
        "reconcile": earnings_reconciler.reconcile_ledger,
        "run_recovery": recovery.run_recovery,
        "persist_and_cache": recovery.persist_and_cache,
    }


class DispatchService:
    """Stateful dispatch front door with idempotency across calls."""

    def __init__(self, dispatch_fn=None):
        self._lock = threading.Lock()
        self._seen_keys = set()
        self._used_drivers = set()
        self._dispatch_fn = dispatch_fn

    def _dispatch(self, drivers, requests, now):
        fn = self._dispatch_fn or _stages()["dispatch"]
        return fn(drivers, requests, now)

    def post_dispatch(self, drivers, request, now):
        with self._lock:
            key = request["dispatch_key"]
            if key in self._seen_keys:
                return 409, {"dispatch_key": key, "status": "duplicate"}
            self._seen_keys.add(key)
            pool = [driver for driver in drivers
                    if driver["driver_id"] not in self._used_drivers]
            out = self._dispatch(pool, [request], now)
            if out["statuses"] != [201]:
                return 409, {"dispatch_key": key, "status": "unfillable"}
            offer = out["offers"][0]
            self._used_drivers.add(offer["driver_id"])
            return 201, {"dispatch_key": key,
                         "driver_id": offer["driver_id"],
                         "zone": offer["zone"], "status": "offered"}


SERVICE = DispatchService()
_LAST_SUMMARY = {}


def health_payload(cfg=None):
    """Health mapping with live backing service probes."""
    cfg = config.load_config() if cfg is None else cfg
    postgres_ok = False
    redis_ok = False
    if cfg.get("PGHOST"):
        try:
            postgres_ok = pg_store.health_check(cfg)
        except Exception:
            postgres_ok = False
    if cfg.get("REDIS_HOST"):
        try:
            redis_ok = cache_store.health_check(cfg)
        except Exception:
            redis_ok = False
    healthy = True
    if cfg.get("PGHOST") and not postgres_ok:
        healthy = False
    if cfg.get("REDIS_HOST") and not redis_ok:
        healthy = False
    return {"status": "ok" if healthy else "degraded",
            "service": "dispatch-recovery",
            "postgres": postgres_ok, "redis": redis_ok}


def handle_request(method, path, body=None, service=None, cfg=None):
    """Route one API call.  Returns a status and payload pair."""
    body = body or {}
    service = service or SERVICE
    cfg = config.load_config() if cfg is None else cfg
    stages = _stages()
    if method == "GET" and path == "/health":
        payload = health_payload(cfg)
        return (200 if payload["status"] == "ok" else 503), payload
    if method == "GET" and path == "/summary":
        cached = None
        if cfg.get("REDIS_HOST"):
            try:
                cached = cache_store.read_cached_summary(cfg)
            except Exception:
                cached = None
        summary = cached or _LAST_SUMMARY.get("summary")
        if summary is None:
            return 404, {"error": "no_summary_yet"}
        return 200, {"summary": summary}
    if method == "POST" and path == "/recovery":
        dataset = body["dataset"] if "dataset" in body else body
        result = stages["run_recovery"](dataset)
        stored = stages["persist_and_cache"](dataset, result, cfg)
        _LAST_SUMMARY["summary"] = reporting.summary_dict(result)
        return 200, {
            "summary": reporting.summary_dict(result),
            "offers": reporting.offer_rows(result),
            "dlq_ids": reporting.dlq_ids(result),
            "fare_results": result["fares"]["results"],
            "adjustments": reporting.adjustment_rows(result),
            "persisted": stored["persisted"],
            "cached": stored["cached"],
        }
    if method == "POST" and path == "/api/v1/dispatch":
        return service.post_dispatch(body["drivers"], body["request"],
                                     body["now"])
    if method == "POST" and path == "/api/v1/dispatch/batch":
        out = stages["dispatch"](body["drivers"], body["requests"],
                                 body["now"])
        return 200, {"offers": out["offers"], "statuses": out["statuses"],
                     "ghost_offers": out["ghost_offers"]}
    if method == "POST" and path == "/api/v1/telemetry/drain":
        out = stages["drain"](body["pings"])
        return 200, {"processed": out["processed"],
                     "dlq_count": out["dlq_count"],
                     "dlq_ids": [ping.get("ping_id")
                                 for ping in out["dlq"]],
                     "lag": out["lag"]}
    if method == "POST" and path == "/api/v1/fares/confirm":
        out = stages["confirm"](body["quotes"], body["confirms"],
                                body["now"])
        return 200, {"results": out["results"],
                     "fare_mismatches": out["fare_mismatches"]}
    if method == "POST" and path == "/api/v1/earnings/reconcile":
        out = stages["reconcile"](body["ledger"], body["payouts"])
        return 200, {"adjustments": out["adjustments"],
                     "drift_cents": out["drift_cents"],
                     "ledger_unchanged": (
                         out["ledger_hash_before"]
                         == out["ledger_hash_after"])}
    return 404, {"error": "unknown_route", "method": method, "path": path}


class _Handler(BaseHTTPRequestHandler):
    def _reply(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            body = {}
        path = self.path.split("?", 1)[0]
        try:
            status, payload = handle_request(method, path, body)
        except Exception as exc:
            status = 500
            payload = {"error": "internal", "detail": str(exc)}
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


def make_server(host, port):
    """Bound but not yet serving HTTP server for tests and serve."""
    return ThreadingHTTPServer((host, port), _Handler)


def run_in_thread(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return thread


def serve(host="0.0.0.0", port=8080):
    server = make_server(host, port)
    print("dispatch-recovery listening on %d" % port, flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
