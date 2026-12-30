#!/usr/bin/env python3
"""Negative controls: cheating or partial variants must fail.

Four variants are built from the reference in throwaway copies:
1. hardcoded recovery: returns memorised values for every input.
2. dispatch guards disabled: zone, key claim and driver reuse
   checks are removed.
3. telemetry accepts everything: corrupt pings are processed.
4. fare and ledger shortcuts: current multiplier charging,
   expiry ignored and adjustments suppressed.
Each must exit non zero under tests.test_outputs.  Writes
audit/negative_controls.txt deterministically.
"""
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

HARDCODED = """
def dispatch(drivers, requests, now):
    return {"offers": [], "statuses": [409] * len(requests),
            "ghost_offers": 0, "drivers_by_id": {}}

def drain_telemetry(pings):
    return {"processed": len(pings), "dlq": [], "dlq_count": 0,
            "lag": 0}

def confirm_fares(quotes, confirms, now):
    return {"results": [{"quote_id": row["quote_id"], "status": 200,
                         "fare_cents": 1500} for row in confirms],
            "fare_mismatches": 0}

def reconcile_ledger(ledger, payouts):
    return {"adjustments": [], "drift_cents": 0,
            "ledger_after": ledger, "ledger_hash_before": "x",
            "ledger_hash_after": "x"}

def run_recovery(dataset):
    return {"ghost_offers": 0, "offers": 0, "dispatch_201": 0,
            "dispatch_409": 0, "processed_pings": 0, "dlq_count": 0,
            "lag": 0, "fare_mismatches": 0, "fare_409": 0,
            "drift_cents": 0, "adjustments": 0,
            "ledger_unchanged": True}
"""

EDIT_VARIANTS = [
    ("dispatch_guards_disabled", [
        ("dispatch_api.py",
         'if driver["zone"] != zone:', "if False:"),
        ("dispatch_api.py",
         'if registry.claim(request["dispatch_key"]):', "if False:"),
        ("dispatch_api.py",
         'if driver["driver_id"] in used_driver_ids:', "if False:"),
    ]),
    ("telemetry_accepts_everything", [
        ("surge_worker.py",
         "if geo.ping_ok(ping):", "if True:"),
    ]),
    ("fare_and_ledger_shortcuts", [
        ("fare_lock.py",
         'quote["locked_multiplier"]', 'quote["current_multiplier"]'),
        ("fare_lock.py",
         'if now > quote["expires_at"]:', "if False:"),
        ("earnings_reconciler.py",
         "if delta != 0:", "if False:"),
    ]),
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


def run_behavior(work):
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "tests.test_outputs"],
        cwd=work, capture_output=True, text=True)
    return proc.returncode


def main():
    lines = []
    all_rejected = True
    with tempfile.TemporaryDirectory() as tmp:
        template = stage_template(tmp)
        variants = [("hardcoded_recovery", None)] + EDIT_VARIANTS
        for name, edits in variants:
            work = os.path.join(tmp, name)
            shutil.copytree(template, work,
                            ignore=shutil.ignore_patterns("__pycache__"))
            if edits is None:
                target = os.path.join(work, APP, "recovery.py")
                with open(target, "w", encoding="utf-8") as fh:
                    fh.write(HARDCODED)
            else:
                for module, old, new in edits:
                    target = os.path.join(work, APP, module)
                    with open(target, encoding="utf-8") as fh:
                        source = fh.read()
                    if old not in source:
                        print("variant edit missing: %s %s" % (name, module),
                              file=sys.stderr)
                        return 1
                    with open(target, "w", encoding="utf-8") as fh:
                        fh.write(source.replace(old, new, 1))
            rc = run_behavior(work)
            rejected = rc != 0
            all_rejected = all_rejected and rejected
            lines.append("%s: %s (suite exit %d)" % (
                name, "rejected" if rejected else "NOT REJECTED", rc))
    lines.append("negative_controls: %s"
                 % ("PASS" if all_rejected else "FAIL"))
    out = os.path.join(ROOT, "audit", "negative_controls.txt")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if all_rejected else 1


if __name__ == "__main__":
    sys.exit(main())
