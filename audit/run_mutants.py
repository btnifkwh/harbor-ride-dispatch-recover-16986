#!/usr/bin/env python3
"""Semantic mutation testing against the reference implementation.

Each mutant is one targeted edit in one stage module of the
reference solution, applied in a throwaway copy of the starting
workspace plus tests.  A mutant is killed when the behavior or
infrastructure suite fails on it.  Writes
audit/mutation_report.json with no timings, so the report is byte
stable across runs.  The gate is at least 30 mutants and a kill
rate of at least 0.95 with every mutant applied.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Child test runs must not leave bytecode that a same size mutant
# edit could be mistaken for.
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
APP = os.path.join("environment", "app")
ROOT_FILES = ("Dockerfile", "docker-compose.yml", "instruction.md",
              "README.md", "task.yaml", "requirements.lock",
              "spdx_inventory.json", "LICENSE_AND_PROVENANCE.md",
              "LICENSE")

# (name, module file, reference text, mutated text)
MUTANTS = [
    ("ttl_29_seconds", "heartbeat.py",
     "HEARTBEAT_TTL_S = 30", "HEARTBEAT_TTL_S = 29"),
    ("ttl_31_seconds", "heartbeat.py",
     "HEARTBEAT_TTL_S = 30", "HEARTBEAT_TTL_S = 31"),
    ("zone_match_ignored", "dispatch_api.py",
     'if driver["zone"] != zone:', "if False:"),
    ("online_check_ignored", "dispatch_api.py",
     "if not heartbeat.is_online(driver):", "if False:"),
    ("freshness_check_ignored", "dispatch_api.py",
     "return heartbeat.is_fresh(driver, now, HEARTBEAT_TTL_S)",
     "return True"),
    ("dispatch_key_not_claimed", "dispatch_api.py",
     'if registry.claim(request["dispatch_key"]):', "if False:"),
    ("driver_reuse_allowed", "dispatch_api.py",
     'if driver["driver_id"] in used_driver_ids:', "if False:"),
    ("offer_status_200", "dispatch_api.py",
     "statuses.append(201)", "statuses.append(200)"),
    ("latitude_cap_89", "geo.py",
     "LATITUDE_MAX = 90.0", "LATITUDE_MAX = 89.0"),
    ("longitude_cap_179", "geo.py",
     "LONGITUDE_MAX = 180.0", "LONGITUDE_MAX = 179.0"),
    ("boolean_coordinate_accepted", "geo.py",
     "return isinstance(value, (int, float)) and not isinstance(value, bool)",
     "return isinstance(value, (int, float))"),
    ("non_finite_accepted", "geo.py",
     "if not math.isfinite(lat) or not math.isfinite(lon):",
     "if False:"),
    ("dlq_not_appended", "surge_worker.py",
     "dlq.append(ping)", "pass"),
    ("processed_not_counted", "surge_worker.py",
     "processed += 1", "processed += 0"),
    ("lag_reported_one", "surge_worker.py",
     '"lag": 0', '"lag": 1'),
    ("expiry_boundary_rejected", "fare_lock.py",
     'if now > quote["expires_at"]:', 'if now >= quote["expires_at"]:'),
    ("expiry_ignored", "fare_lock.py",
     'if now > quote["expires_at"]:', "if False:"),
    ("current_multiplier_charged", "fare_lock.py",
     'quote["locked_multiplier"]', 'quote["current_multiplier"]'),
    ("rounding_half_even", "money.py",
     "quantize(CENT, rounding=ROUND_HALF_UP)", "quantize(CENT)"),
    ("unknown_quote_409", "fare_lock.py",
     '"status": 404', '"status": 409'),
    ("fare_status_201", "fare_lock.py",
     '"status": 200', '"status": 201'),
    ("adjustment_sign_reversed", "earnings_reconciler.py",
     "delta = expected.get(driver_id, 0) - paid.get(driver_id, 0)",
     "delta = paid.get(driver_id, 0) - expected.get(driver_id, 0)"),
    ("adjustment_reason_changed", "earnings_reconciler.py",
     'ADJUSTMENT_REASON = "failover_reconcile"',
     'ADJUSTMENT_REASON = "other_reason"'),
    ("drift_off_by_one", "earnings_reconciler.py",
     "drift = sum(expected.values()) - sum(adjusted_paid.values())",
     "drift = sum(expected.values()) - sum(adjusted_paid.values()) + 1"),
    ("overpayment_not_adjusted", "earnings_reconciler.py",
     "if delta != 0:", "if delta > 0:"),
    ("format_cents_unpadded", "money.py",
     '"%s%d.%02d"', '"%s%d.%d"'),
    ("split_loses_remainder", "money.py",
     "base + (1 if index < remainder else 0)", "base"),
    ("stale_classified_available", "heartbeat.py",
     'return "stale"', 'return "available"'),
    ("registry_repeat_not_reported", "idempotency.py",
     "self._duplicates += 1\n                return True",
     "self._duplicates += 1\n                return False"),
    ("missing_section_accepted", "validation.py",
     'raise DatasetError("dataset is missing %s" % section)',
     "return []"),
    ("cache_ttl_sixty", "config.py",
     '"CACHE_TTL_SECONDS": "3600"', '"CACHE_TTL_SECONDS": "60"'),
    ("offer_statement_placeholder_dropped", "pg_store.py",
     '"zone) VALUES (%s, %s, %s) "', '"zone) VALUES (%s, %s) "'),
    ("summary_cache_key_changed", "cache_store.py",
     'SUMMARY_KEY = "harbor:recovery:summary"',
     'SUMMARY_KEY = "harbor:recovery:other"'),
    ("health_status_inverted", "server.py",
     '"status": "ok" if healthy else "degraded"',
     '"status": "degraded" if healthy else "ok"'),
    ("slo_status_inverted", "metrics.py",
     "status = {key: metrics[key] == 0 for key in SLO_KEYS}",
     "status = {key: metrics[key] != 0 for key in SLO_KEYS}"),
    ("summary_offers_key_dropped", "reporting.py",
     '"ghost_offers", "offers",', '"ghost_offers",'),
    ("seed_driver_count_changed", "seed_data.py",
     "for i in range(220):", "for i in range(219):"),
    ("audit_verify_always_false", "audit_trail.py",
     "return previous == self._head", "return False"),
    ("identifier_not_stripped", "models.py",
     "return str(value).strip()", "return str(value)"),
]


def stage_template(tmp):
    work = os.path.join(tmp, "reference")
    shutil.copytree(os.path.join(ROOT, "environment"),
                    os.path.join(work, "environment"))
    shutil.copytree(os.path.join(ROOT, "tests"), os.path.join(work, "tests"))
    for name in ROOT_FILES:
        shutil.copy(os.path.join(ROOT, name), os.path.join(work, name))
    subprocess.run(
        [sys.executable, os.path.join(ROOT, "solution", "apply_patch.py"),
         os.path.join(ROOT, "solution", "reference.patch"), work],
        check=True, capture_output=True, text=True)
    return work


def run_suite(work):
    proc = subprocess.run(
        [sys.executable, "-m", "unittest",
         "tests.test_outputs", "tests.test_infrastructure",
         "tests.test_api"],
        cwd=work, capture_output=True, text=True)
    return proc.returncode


def main():
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        template = stage_template(tmp)
        if run_suite(template) != 0:
            print("reference does not pass; mutants meaningless",
                  file=sys.stderr)
            return 1
        for name, module, old, new in MUTANTS:
            work = os.path.join(tmp, "mut_" + name)
            shutil.copytree(template, work,
                            ignore=shutil.ignore_patterns("__pycache__"))
            target = os.path.join(work, APP, module)
            with open(target, encoding="utf-8") as fh:
                source = fh.read()
            if old not in source:
                results.append({"mutant": name, "module": module,
                                "status": "not_applied"})
                continue
            with open(target, "w", encoding="utf-8") as fh:
                fh.write(source.replace(old, new, 1))
            rc = run_suite(work)
            results.append({"mutant": name, "module": module,
                            "status": "killed" if rc != 0 else "survived"})
    killed = sum(1 for row in results if row["status"] == "killed")
    report = {
        "mutants_total": len(results),
        "killed": killed,
        "survived": [row["mutant"] for row in results
                     if row["status"] == "survived"],
        "not_applied": [row["mutant"] for row in results
                        if row["status"] == "not_applied"],
        "kill_rate": round(killed / len(results), 4) if results else 0,
        "results": results,
    }
    out = os.path.join(ROOT, "audit", "mutation_report.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print("mutants: %d/%d killed (%.1f%%)" % (
        killed, len(results), 100.0 * report["kill_rate"]))
    ok = (len(results) >= 30 and report["kill_rate"] >= 0.95
          and not report["not_applied"])
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
