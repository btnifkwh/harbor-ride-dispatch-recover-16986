#!/usr/bin/env python3
"""Run one milestone checkpoint check in a throwaway staging area.

Usage: python3 audit/checkpoint_check.py m1 [--out-dir DIR]

Each checkpoint runs a concrete slice of the suite: module and
schema shape for m1, reference stage rules for m2,
alternative incident and container shape for m3, and mutation
plus negative control evidence for m4.  Staged copies live in a
temporary directory, so the shipped tree is never modified.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
ROOT_FILES = ("Dockerfile", "docker-compose.yml", "instruction.md",
              "README.md", "task.yaml", "requirements.lock",
              "spdx_inventory.json", "LICENSE_AND_PROVENANCE.md",
              "LICENSE")


def stage(tmp, patch):
    work = os.path.join(tmp, "staged")
    shutil.copytree(os.path.join(ROOT, "environment"),
                    os.path.join(work, "environment"))
    shutil.copytree(os.path.join(ROOT, "tests"),
                    os.path.join(work, "tests"))
    for name in ROOT_FILES:
        shutil.copy(os.path.join(ROOT, name), os.path.join(work, name))
    if patch:
        subprocess.run(
            [sys.executable,
             os.path.join(ROOT, "solution", "apply_patch.py"),
             os.path.join(ROOT, "solution", patch), work],
            check=True, capture_output=True, text=True)
    return work


def run_tests(cwd, names):
    proc = subprocess.run(
        [sys.executable, "-B", "-m", "unittest"] + names,
        cwd=cwd, capture_output=True, text=True)
    sys.stdout.write(proc.stdout)
    sys.stderr.write(proc.stderr)
    return proc.returncode


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("checkpoint")
    parser.add_argument("--out-dir", default=None)
    args = parser.parse_args(argv)
    checkpoint = args.checkpoint
    with tempfile.TemporaryDirectory() as tmp:
        if checkpoint == "m1":
            code = run_tests(ROOT, [
                "tests.test_infrastructure.ModuleSurfaceTest",
                "tests.test_infrastructure.SchemaTest",
                "tests.test_infrastructure.ContainerTest",
                "tests.test_infrastructure.LicenseTest"])
        elif checkpoint == "m2":
            work = stage(tmp, "reference.patch")
            code = run_tests(work, [
                "tests.test_outputs.DispatchTests",
                "tests.test_outputs.TelemetryTests",
                "tests.test_outputs.FareTests",
                "tests.test_outputs.LedgerTests"])
        elif checkpoint == "m3":
            work = stage(tmp, "alt_impl.patch")
            code = run_tests(work, [
                "tests.test_outputs.IncidentIntegrationTests",
                "tests.test_infrastructure.ContainerTest",
                "tests.test_infrastructure.PgSinkTest",
                "tests.test_infrastructure.CacheStoreTest",
                "tests.test_infrastructure.DocsTest"])
        elif checkpoint == "m4":
            with open(os.path.join(ROOT, "audit",
                                   "mutation_report.json"),
                      encoding="utf-8") as fh:
                report = json.load(fh)
            with open(os.path.join(ROOT, "audit",
                                   "negative_controls.txt"),
                      encoding="utf-8") as fh:
                controls = fh.read()
            ok = (report["mutants_total"] >= 30
                  and report["kill_rate"] >= 0.95
                  and not report["not_applied"]
                  and controls.strip().endswith("PASS"))
            print("mutants %d/%d kill_rate %.4f" % (
                report["killed"], report["mutants_total"],
                report["kill_rate"]))
            code = 0 if ok else 1
        else:
            print("unknown checkpoint: %s" % checkpoint,
                  file=sys.stderr)
            return 2
    summary = "checkpoint %s: %s" % (
        checkpoint, "PASS" if code == 0 else "FAIL")
    print(summary)
    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)
        with open(os.path.join(
                args.out_dir, "checkpoint_%s.txt" % checkpoint),
                "w", encoding="utf-8") as fh:
            fh.write(summary + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main())
