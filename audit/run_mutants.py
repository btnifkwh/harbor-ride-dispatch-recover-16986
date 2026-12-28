"""Real mutation testing against the behavioural grader.

Each mutant is a single semantic edit to the reference-fixed core.
The mutant is written into an isolated copy, the grader runs for real,
and the mutant counts as killed only when the grader exits non-zero.
"""
import json
import pathlib
import shutil
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from run_case import ROOT, apply_patch, fresh_copy, run_tests

MUTANTS = [('ttl_value_300', 'HEARTBEAT_TTL_S = 30', 'HEARTBEAT_TTL_S = 300'), ('ttl_boundary_ge', 'age > HEARTBEAT_TTL_S', 'age >= HEARTBEAT_TTL_S'), ('offline_check_removed', 'if driver["status"] != "online":', 'if False:'), ('zone_check_removed', 'if driver["zone"] != request["zone"]:', 'if False:'), ('dedup_removed', 'if key in seen_keys:', 'if False:'), ('driver_reuse_allowed', 'used_drivers.add(chosen["driver_id"])', 'pass'), ('seen_key_not_recorded', 'seen_keys.add(key)\n        chosen = None', '        chosen = None'), ('finite_check_removed', 'if not math.isfinite(lat) or not math.isfinite(lon):', 'if False:'), ('lat_upper_bound_wide', 'lat > 90.0', 'lat > 900.0'), ('lon_upper_bound_wide', 'lon > 180.0', 'lon > 1800.0'), ('lat_lower_bound_wide', 'lat < -90.0', 'lat < -900.0'), ('lon_lower_bound_wide', 'lon < -180.0', 'lon < -1800.0'), ('dlq_append_dropped', 'dlq.append(ping)', 'pass'), ('processed_not_counted', 'processed += 1', 'processed += 0'), ('lag_formula_wrong', 'lag = valid_total - processed', 'lag = valid_total'), ('number_check_removed', 'if not _is_number(lat) or not _is_number(lon):', 'if False:'), ('fare_uses_current', 'Decimal(str(quote["locked_multiplier"]))', 'Decimal(str(quote["current_multiplier"]))'), ('fare_expiry_removed', 'if now > quote["expires_at"]:', 'if False:'), ('fare_expiry_boundary', 'now > quote["expires_at"]', 'now >= quote["expires_at"]'), ('fare_rounding_down', 'fare = int((Decimal(quote["base_cents"]) * multiplier).quantize(', 'fare = int((Decimal(quote["base_cents"]) * multiplier - Decimal("0.5")).quantize('), ('fare_unknown_status', '"status": 404', '"status": 409'), ('fare_expired_status', '"status": 409', '"status": 200'), ('ledger_delta_sign_flip', 'delta = expected.get(driver_id, 0) - paid.get(driver_id, 0)', 'delta = paid.get(driver_id, 0) - expected.get(driver_id, 0)'), ('ledger_adjustments_skipped', 'if delta != 0:', 'if delta > 100000:'), ('ledger_history_mutated', 'ledger_after = copy.deepcopy(ledger)', 'ledger_after = copy.deepcopy(ledger)\n    if ledger_after:\n        ledger_after[0]["amount_cents"] += 1'), ('ledger_drift_off_by_one', 'drift = sum(expected.values()) - adjusted_total', 'drift = sum(expected.values()) - adjusted_total + 1'), ('adjustment_amount_off_by_one', '"amount_cents": delta', '"amount_cents": delta + 1'), ('dispatch_created_status', 'statuses.append(201)', 'statuses.append(200)'), ('dispatch_conflict_status', 'statuses.append(409)\n            continue\n        seen_keys.add(key)', 'statuses.append(201)\n            continue\n        seen_keys.add(key)'), ('fare_mismatch_counter', 'if fare != expected:', 'if fare == expected:')]


def main():
    started = time.time()
    results = []
    for name, old, new in MUTANTS:
        tmp, work = fresh_copy()
        try:
            apply_patch(work, "solution/reference.patch")
            target = work / "environment" / "app" / "recovery.py"
            source = target.read_text(encoding="utf-8")
            if old not in source:
                results.append({"mutant": name, "status": "invalid",
                                "detail": "pattern not found"})
                continue
            target.write_text(source.replace(old, new, 1), encoding="utf-8")
            code, output, seconds = run_tests(work, "tests.test_outputs")
            results.append({"mutant": name,
                            "status": "killed" if code != 0 else "survived",
                            "exit_code": code, "seconds": seconds})
            print(name, results[-1]["status"], seconds)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    killed = sum(1 for r in results if r["status"] == "killed")
    total = len(results)
    report = {"total_mutants": total, "killed": killed,
              "survived": [r["mutant"] for r in results if r["status"] != "killed"],
              "kill_rate_percent": round(100.0 * killed / total, 2) if total else 0,
              "duration_seconds": round(time.time() - started, 3),
              "results": results}
    out = ROOT / "audit" / "mutation_report.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("total_mutants", "killed", "kill_rate_percent",
                       "duration_seconds")}))
    return 0 if total >= 24 and report["kill_rate_percent"] >= 85 else 1


if __name__ == "__main__":
    sys.exit(main())
