"""Infrastructure checks for the live dispatch recovery stack.

These tests pin the package shape the host audit relies on:
module surface and call coverage, the single Postgres init
schema, container packaging, locked drivers, SPDX inventory,
parameterised statements, cache behaviour and documentation
consistency.  Behavioural service levels live in the outputs
suite; here the fixture replay only proves the surfaces agree.
"""
import ast
import collections
import http.client
import json
import os
import sys
import threading
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
ENV_DIR = os.path.join(ROOT, "environment")
APP_DIR = os.path.join(ENV_DIR, "app")
sys.path.insert(0, ENV_DIR)


def read_rel(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def app_sources():
    rows = {}
    for name in sorted(os.listdir(APP_DIR)):
        if name.endswith(".py"):
            rows[name] = read_rel(os.path.join("environment", "app", name))
    return rows


class ModuleSurfaceTest(unittest.TestCase):
    def test_starting_codebase_has_real_module_surface(self):
        sources = app_sources()
        self.assertGreaterEqual(len(sources), 14)
        total = sum(len(text.encode("utf-8"))
                    for text in sources.values())
        self.assertGreaterEqual(total, 55000)
        for name, text in sources.items():
            self.assertGreater(len(text), 300, name)

    def test_repeated_line_rate_is_bounded(self):
        lines = []
        for text in app_sources().values():
            for line in text.splitlines():
                stripped = line.strip()
                if stripped:
                    lines.append(stripped)
        counts = collections.Counter(lines)
        repeated = sum(value - 1 for value in counts.values()
                       if value > 1)
        self.assertLessEqual(repeated / len(lines), 0.20)

    def test_recovery_imports_every_business_module(self):
        tree = ast.parse(app_sources()["recovery.py"])
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level:
                if node.module:
                    imported.add(node.module.split(".")[0])
                else:
                    for alias in node.names:
                        imported.add(alias.name.split(".")[0])
        business = {name[:-3] for name in app_sources()
                    if not name.startswith("__")}
        self.assertEqual(business - imported - {"recovery"}, set())

    def test_stage_modules_import_without_side_effects(self):
        import importlib

        for name in sorted(app_sources()):
            if name.startswith("__"):
                continue
            module = importlib.import_module("app." + name[:-3])
            self.assertIsNotNone(module, name)

    def test_entrypoints_call_every_stage_offline(self):
        from app import cli, recovery, seed_data, server

        executed = set()
        app_prefix = os.path.abspath(APP_DIR) + os.sep

        def tracer(frame, event, arg):
            filename = os.path.abspath(frame.f_code.co_filename)
            if filename.startswith(app_prefix):
                executed.add(os.path.basename(filename)[:-3])
                return tracer
            return None

        dataset = json.loads(read_rel(
            "environment/fixtures/incident.json"))
        previous = sys.gettrace()
        sys.settrace(tracer)
        try:
            result = recovery.run_recovery(dataset, cfg={})
            recovery.persist_and_cache(dataset, result, cfg={})
            server.handle_request("GET", "/health", cfg={})
            server.handle_request("POST", "/recovery",
                                  {"dataset": dataset}, cfg={})
            cli.format_summary(result)
            seed_data.dataset_profile(dataset)
        finally:
            sys.settrace(previous)
        business = {name[:-3] for name in app_sources()
                    if not name.startswith("__")}
        self.assertEqual(business - executed, set())


class HelperContractTest(unittest.TestCase):
    def test_money_geo_heartbeat_exact_values(self):
        from app import geo, heartbeat, money

        self.assertEqual(money.fare_cents(105, 1.5), 158)
        self.assertEqual(money.fare_cents(1234, 1.25), 1543)
        self.assertEqual(money.format_cents(-705), "-7.05")
        self.assertEqual(money.split_cents(100, 3), [34, 33, 33])
        self.assertTrue(geo.coordinate_ok(90.0, 180.0))
        self.assertTrue(geo.coordinate_ok(-90.0, -180.0))
        self.assertFalse(geo.coordinate_ok(True, 0))
        self.assertEqual(geo.classify_coordinate(None, 0),
                         "missing_coordinate")
        self.assertEqual(geo.classify_coordinate(91.0, 0),
                         "latitude_out_of_range")
        driver = {"driver_id": "d", "status": "online", "zone": "z",
                  "last_heartbeat": 1000}
        self.assertTrue(heartbeat.is_fresh(driver, 1030))
        self.assertFalse(heartbeat.is_fresh(driver, 1031))
        self.assertEqual(heartbeat.classify_driver(driver, 2000),
                         "stale")

    def test_registry_validation_reporting_and_audit(self):
        from app import audit_trail, idempotency, reporting, validation

        registry = idempotency.KeyRegistry()
        self.assertFalse(registry.claim("k1"))
        self.assertTrue(registry.claim("k1"))
        registry.record_offer("k1", "drv-a")
        self.assertEqual(registry.offer_for("k1"), "drv-a")
        with self.assertRaises(validation.DatasetError):
            validation.validate_dataset({"now": 1})
        log = audit_trail.EventLog()
        log.record("dispatch", {"offers": 1})
        log.record("ledger", {"drift_cents": 0})
        self.assertTrue(log.verify())
        from app import metrics, models

        self.assertTrue(metrics.slo_met({
            "ghost_offers": 0, "lag": 0, "fare_mismatches": 0,
            "drift_cents": 0, "ledger_unchanged": True}))
        self.assertEqual(models.normalize_driver({
            "driver_id": " drv-a ", "status": " online ",
            "zone": " z1 ", "last_heartbeat": 1})["driver_id"], "drv-a")
        self.assertEqual(reporting.summary_dict({
            "ghost_offers": 0, "offers": 1, "dispatch_201": 1,
            "dispatch_409": 0, "processed_pings": 2, "dlq_count": 1,
            "lag": 0, "fare_mismatches": 0, "fare_409": 0,
            "drift_cents": 0, "adjustments": 1,
            "ledger_unchanged": True})["offers"], 1)

    def test_config_never_describes_a_credential(self):
        from app import config

        cfg = config.load_config({"PGHOST": "db", "PGPASSWORD": "hidden",
                                  "REDIS_HOST": "cache"})
        described = config.describe(cfg)
        self.assertNotIn("hidden", json.dumps(described))
        self.assertTrue(described["live_configured"])
        self.assertEqual(config.cache_ttl(cfg), 3600)


class SchemaTest(unittest.TestCase):
    def test_single_init_schema_file(self):
        sql_files = []
        for dirpath, _dirnames, filenames in os.walk(ROOT):
            if ".git" in dirpath:
                continue
            for name in filenames:
                if name.endswith(".sql"):
                    sql_files.append(os.path.relpath(
                        os.path.join(dirpath, name), ROOT))
        self.assertEqual(sql_files,
                         ["environment/db/init/01_schema.sql"])

    def test_schema_tables_checks_and_indexes(self):
        schema = read_rel("environment/db/init/01_schema.sql")
        for table in ("drivers", "dispatch_offers", "telemetry_dlq",
                      "fare_quotes", "fare_confirmations",
                      "trip_ledger", "driver_payouts",
                      "earnings_adjustments", "recovery_snapshots"):
            self.assertIn("CREATE TABLE IF NOT EXISTS " + table, schema)
        self.assertIn("trip_ledger_no_update", schema)
        self.assertIn("UNIQUE (driver_id, reason)", schema)
        self.assertIn("CHECK (status IN ('online', 'offline'))", schema)
        self.assertGreaterEqual(schema.count("CREATE INDEX"), 4)


class ContainerTest(unittest.TestCase):
    def test_dockerfile_pinned_locked_and_clean(self):
        dockerfile = read_rel("Dockerfile")
        self.assertIn("FROM python:3.12.7-slim-bookworm", dockerfile)
        self.assertIn("PYTHONDONTWRITEBYTECODE=1", dockerfile)
        self.assertIn("PYTHONUNBUFFERED=1", dockerfile)
        self.assertIn("pip install --no-cache-dir -r requirements.lock",
                      dockerfile)
        self.assertIn("COPY environment/app", dockerfile)
        self.assertIn("COPY environment/db/init", dockerfile)
        self.assertIn("COPY environment/fixtures", dockerfile)
        self.assertIn("COPY instruction.md", dockerfile)
        for marker in ("tests/", "verifier/", "solution/",
                       "checkpoints/", "audit/", "verification/"):
            self.assertNotIn(marker, dockerfile)

    def test_requirements_lock_pins_real_drivers(self):
        lock = read_rel("requirements.lock")
        self.assertIn("pg8000==1.31.2", lock)
        self.assertIn("redis==5.2.1", lock)
        self.assertIn("scramp==1.4.5", lock)
        self.assertIn("asn1crypto==1.5.1", lock)

    def test_compose_live_services_on_internal_network(self):
        compose = read_rel("docker-compose.yml")
        for service in ("db:", "cache:", "api:", "solve:", "verify:"):
            self.assertIn(service, compose)
        self.assertIn("postgres:16.4-alpine", compose)
        self.assertIn("redis:7.2-alpine", compose)
        self.assertIn("pg_isready", compose)
        self.assertIn("redis-cli", compose)
        self.assertIn("driver: bridge", compose)
        self.assertIn("internal: true", compose)
        self.assertNotIn("network_mode", compose)
        self.assertIn("REQUIRE_LIVE_INFRA", compose)
        self.assertIn("API_BASE_URL: http://api:8080", compose)
        self.assertIn("./environment:/workspace/environment", compose)
        self.assertIn(
            "./environment/app:/workspace/environment/app:ro", compose)
        verify_section = compose.split("\n  verify:", 1)[-1]
        self.assertIn(
            'command: ["python3", "-B", "-m", "unittest", '
            '"discover", "-s", "tests", "-v"]', verify_section)
        self.assertNotIn("verify_all", verify_section)


class LicenseTest(unittest.TestCase):
    def test_spdx_inventory_covers_drivers(self):
        inventory = json.loads(read_rel("spdx_inventory.json"))
        self.assertEqual(inventory["spdxVersion"], "SPDX-2.3")
        packages = {row["name"]: row for row in inventory["packages"]}
        self.assertEqual(packages["pg8000"]["licenseConcluded"],
                         "BSD-3-Clause")
        self.assertEqual(packages["redis"]["licenseConcluded"], "MIT")
        for name in ("scramp", "asn1crypto", "python-dateutil", "six",
                     "python", "postgres", "redis-server"):
            self.assertIn(name, packages)
        for row in inventory["packages"]:
            for copyleft in ("GPL", "AGPL", "LGPL"):
                self.assertNotIn(copyleft, row["licenseConcluded"])


class PgSinkTest(unittest.TestCase):
    def test_statement_plan_is_fully_parameterized(self):
        from app import pg_store

        plan = pg_store.statement_plan()
        self.assertEqual(sorted(plan), sorted(pg_store.STATEMENTS))
        expected_counts = {"driver": 4, "offer": 3, "dlq": 4,
                           "quote": 5, "confirmation": 3, "ledger": 3,
                           "payout": 2, "adjustment": 3, "snapshot": 7}
        for name, row in plan.items():
            self.assertEqual(row["placeholders"],
                             expected_counts[name], name)
            self.assertNotIn("'", row["sql"].split("VALUES")[0]
                             .replace("ON CONFLICT", ""), name)
        source = app_sources()["pg_store.py"]
        self.assertIn("pg8000.dbapi", source)
        self.assertIn("finally:", source)

    def test_persist_without_host_is_noop(self):
        from app import pg_store

        self.assertIsNone(pg_store.persist_recovery({}, {}, {}))
        self.assertFalse(pg_store.health_check({}))


class CacheStoreTest(unittest.TestCase):
    def test_memory_fallback_roundtrip(self):
        from app import cache_store

        store = cache_store.MemoryStore()
        self.assertTrue(store.ping())
        self.assertTrue(store.setex("k", 60, "v"))
        self.assertEqual(store.get("k"), "v")
        self.assertEqual(store.sadd("s", "a", "b"), 2)
        self.assertEqual(store.smembers("s"), {"a", "b"})
        self.assertGreater(store.ttl("k"), 0)
        self.assertEqual(store.delete("k"), 1)
        self.assertEqual(cache_store.key_plan()["summary"],
                         "harbor:recovery:summary")
        source = app_sources()["cache_store.py"]
        self.assertIn("redis.Redis", source)
        for verb in ("ping", "setex", "get", "delete", "sadd"):
            self.assertIn("client." + verb, source)


class HttpTest(unittest.TestCase):
    def test_http_server_endpoints_over_tcp(self):
        from app import server

        httpd = server.make_server("127.0.0.1", 0)
        thread = threading.Thread(target=httpd.serve_forever,
                                  daemon=True)
        thread.start()
        try:
            port = httpd.server_address[1]
            conn = http.client.HTTPConnection("127.0.0.1", port,
                                              timeout=5)
            conn.request("GET", "/health")
            response = conn.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 200)
            self.assertEqual(payload["status"], "ok")
            dataset = json.loads(read_rel(
                "environment/fixtures/incident.json"))
            body = json.dumps({"dataset": dataset})
            conn.request("POST", "/recovery", body,
                         {"Content-Type": "application/json"})
            response = conn.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(response.status, 200)
            self.assertEqual(payload["summary"]["ghost_offers"], 0)
            self.assertEqual(payload["summary"]["lag"], 0)
            self.assertEqual(payload["summary"]["drift_cents"], 0)
            self.assertTrue(payload["cached"]["summary_roundtrip"])
            conn.close()
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)

    def test_cli_summary_and_usage(self):
        from app import cli

        self.assertEqual(cli.main(["bogus-seed"]), 2)


class DocsTest(unittest.TestCase):
    def test_docs_describe_live_stack_consistently(self):
        for rel in ("instruction.md", "README.md", "task.yaml",
                    "LICENSE_AND_PROVENANCE.md"):
            text = read_rel(rel)
            self.assertIn("3.0.0", text, rel)
            lowered = text.lower()
            for phrase in ("no database driver", "without a server",
                           "standard library only"):
                self.assertNotIn(phrase, lowered, rel)
            for char in ("\u2014", "\u2013", "\u2022", "\u2192"):
                self.assertNotIn(char, text, rel)
        instruction = read_rel("instruction.md")
        for marker in ("pg8000", "redis", "postgres:16.4-alpine",
                       "redis:7.2-alpine", "harbor:recovery:summary",
                       "REQUIRE_LIVE_INFRA"):
            self.assertIn(marker, instruction)


if __name__ == "__main__":
    unittest.main()
