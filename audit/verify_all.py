#!/usr/bin/env python3
"""Full verification for the harbor dispatch recovery task.

Proves, in throwaway copies so the shipped tree stays at
baseline: the untouched workspace fails, the reference and
alternative implementations pass the behavior, anti cheat,
infrastructure and live integration suites, the fixture replays
twice byte identically, negative controls are rejected, mutants
are killed, milestones replay, the compliance scan is clean,
and the checksum manifest verifies.  Live integration checks
run for real when the compose verify environment is present and
skip in a plain offline checkout.  Every log written here is
deterministic, so a second run changes nothing and the manifest
still checks out.

Live host verification may patch this workspace before building
the API service, so the API runs the oracle or alternative code.
In that state this script first copies the package to a temporary
directory, reverses the applied solution there to reconstruct
the baseline, and reruns itself in that normalized copy.  The
patched workspace itself is left untouched.
"""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
AUDIT = os.path.join(ROOT, "audit")
FAILURES = []
ROOT_FILES = ("Dockerfile", "docker-compose.yml", "instruction.md",
              "README.md", "task.yaml", "requirements.lock",
              "spdx_inventory.json", "LICENSE_AND_PROVENANCE.md",
              "LICENSE")
GENERATED_LOGS = ("nop_result.txt", "oracle_result.txt",
                  "alt_impl_result.txt", "repro_hashes.txt",
                  "negative_controls.txt", "mutation_report.json",
                  "milestones_report.json", "compliance_scan.txt")


def note(ok, label):
    print("%s: %s" % (label, "PASS" if ok else "FAIL"))
    if not ok:
        FAILURES.append(label)
    return ok


def write_log(name, lines):
    with open(os.path.join(AUDIT, name), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def make_writable(path):
    """Make a disposable staged copy writable.

    A bind mounted checkout can carry read only modes into the
    copy.  Staging must still be able to patch and test it.
    """
    for dirpath, dirnames, filenames in os.walk(path):
        try:
            os.chmod(dirpath, 0o755)
        except OSError:
            pass
        for name in filenames:
            target = os.path.join(dirpath, name)
            try:
                mode = stat.S_IMODE(os.stat(target).st_mode)
                os.chmod(target, mode | stat.S_IWUSR)
            except OSError:
                pass


def run_patch(patch, work, reverse=False):
    command = [sys.executable, "-B",
               os.path.join(ROOT, "solution", "apply_patch.py")]
    if reverse:
        command.append("--reverse")
    command.extend([os.path.join(ROOT, "solution", patch), work])
    proc = subprocess.run(command, capture_output=True, text=True)
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(
            "patch staging failed for %s%s: %s"
            % (patch, " (reverse)" if reverse else "", detail))
    return proc


def normalize_to_baseline(work):
    """Reverse an applied solution in a staged copy, if present.

    Strict reverse application succeeds only for the patch that
    is actually present.  A baseline copy rejects both reversals
    and is left unchanged.
    """
    for patch in ("reference.patch", "alt_impl.patch"):
        try:
            run_patch(patch, work, reverse=True)
            return patch
        except RuntimeError:
            continue
    return None


def stage(tmp, name, patch=None):
    work = os.path.join(tmp, name)
    shutil.copytree(os.path.join(ROOT, "environment"),
                    os.path.join(work, "environment"))
    shutil.copytree(os.path.join(ROOT, "tests"),
                    os.path.join(work, "tests"))
    for name in ROOT_FILES:
        shutil.copy(os.path.join(ROOT, name), os.path.join(work, name))
    make_writable(work)
    # The shipped tree is normally the baseline, but a live host
    # run may have patched it for the API service.  Reconstruct
    # the baseline in every staged copy before applying the
    # variant under test, so NOP really is the untouched task.
    normalize_to_baseline(work)
    if patch:
        run_patch(patch, work)
    return work


def patch_transition_check(tmp):
    """Prove staging works from baseline, oracle and alt states."""
    work = os.path.join(tmp, "patch_transitions")
    shutil.copytree(os.path.join(ROOT, "environment"),
                    os.path.join(work, "environment"))
    make_writable(work)
    normalize_to_baseline(work)
    run_patch("reference.patch", work)
    # Reapplying the same patch and converting between the two
    # solutions must both work, including on a read only staged
    # file inherited from the checkout.
    target = os.path.join(work, "environment", "app",
                          "dispatch_api.py")
    os.chmod(target, 0o444)
    run_patch("reference.patch", work)
    run_patch("alt_impl.patch", work)
    run_patch("reference.patch", work)
    return True


def applied_solution_patch():
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "probe")
        shutil.copytree(os.path.join(ROOT, "environment"),
                        os.path.join(work, "environment"))
        make_writable(work)
        return normalize_to_baseline(work)


def maybe_reexec_normalized():
    """Rerun in a baseline copy when this workspace is patched."""
    if os.environ.get("VERIFY_ALL_NORMALIZED") == "1":
        return None
    patch = applied_solution_patch()
    read_only = not os.access(AUDIT, os.W_OK)
    if not patch and not read_only:
        return None
    if patch:
        print("workspace contains %s; verifying in a normalized "
              "baseline copy" % patch)
    else:
        print("workspace audit directory is read only; verifying "
              "in a writable copy")
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "workspace")
        shutil.copytree(
            ROOT, work,
            ignore=shutil.ignore_patterns(
                ".git", ".gitignore", "__pycache__",
                ".ruff_cache", "*.pyc"))
        make_writable(work)
        if patch:
            # run_patch resolves the applier from ROOT, while the
            # target is the normalized copy.
            run_patch(patch, work, reverse=True)
        env = dict(os.environ)
        env["VERIFY_ALL_NORMALIZED"] = "1"
        env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
        proc = subprocess.run(
            [sys.executable, "-B",
             os.path.join(work, "audit", "verify_all.py")],
            cwd=work, env=env)
        if proc.returncode == 0:
            for name in GENERATED_LOGS:
                source = os.path.join(work, "audit", name)
                if os.path.exists(source):
                    try:
                        shutil.copy2(source, os.path.join(AUDIT, name))
                    except OSError:
                        pass
        return proc.returncode


def run_suite(work, module="tests.test_outputs", quiet=False):
    if isinstance(module, (list, tuple)):
        command = [sys.executable, "-B", "-m", "unittest"] + list(module)
    else:
        command = [sys.executable, "-B", "-m", "unittest", module]
    proc = subprocess.run(command, cwd=work, capture_output=True,
                          text=True)
    ran = re.search(r"Ran (\d+) tests", proc.stderr)
    count = int(ran.group(1)) if ran else 0
    tail = [line for line in proc.stderr.splitlines() if line.strip()]
    result = tail[-1].split(" (")[0] if tail else ""
    if proc.returncode != 0 and not quiet:
        sys.stderr.write(proc.stderr)
    return proc.returncode, count, result


def fixture_replay(work, tmp):
    hashes = []
    totals = None
    for label in ("replay_a", "replay_b"):
        code = (
            "import json, sys; sys.path.insert(0, 'environment');"
            "from app import recovery, seed_data;"
            "r = recovery.run_recovery(seed_data.build_dataset());"
            "print(json.dumps(r['summary'], sort_keys=True))"
        )
        proc = subprocess.run([sys.executable, "-B", "-c", code],
                              cwd=work, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr)
        totals = json.loads(proc.stdout.strip())
        hashes.append(hashlib.sha256(
            proc.stdout.strip().encode("utf-8")).hexdigest())
    return hashes, totals


def compliance_scan():
    proc = subprocess.run(
        [sys.executable, "-B",
         os.path.join(AUDIT, "compliance_scan.py"),
         "--out-dir", AUDIT],
        capture_output=True, text=True)
    sys.stdout.write(proc.stdout)
    if proc.returncode != 0:
        sys.stderr.write(proc.stderr)
    return proc.returncode == 0


def main():
    normalized_rc = maybe_reexec_normalized()
    if normalized_rc is not None:
        return normalized_rc
    with tempfile.TemporaryDirectory() as tmp:
        try:
            transitions_ok = patch_transition_check(tmp)
        except RuntimeError as exc:
            sys.stderr.write("%s\n" % exc)
            transitions_ok = False
        note(transitions_ok, "patch staging transitions")

        nop = stage(tmp, "nop")
        rc, count, result = run_suite(
            nop, ("tests.test_outputs", "tests.test_live_integration"),
            quiet=True)
        write_log("nop_result.txt", [
            "baseline: untouched multi module environment/app package",
            "suite: tests.test_outputs and tests.test_live_integration, "
            "%d tests" % count,
            "exit_code: %d" % rc,
            "result: %s" % result,
            "expectation: FAIL (empty submission must not pass)",
        ])
        note(rc != 0, "nop baseline fails")

        oracle = stage(tmp, "oracle", "reference.patch")
        rc, count, result = run_suite(oracle, "tests.test_outputs")
        rc_rest, count_rest, result_rest = run_suite(
            oracle, ("tests.test_anti_cheat",
                     "tests.test_infrastructure",
                     "tests.test_live_integration",
                     "tests.test_api",
                     "tests.test_properties"))
        hashes, totals = fixture_replay(oracle, tmp)
        write_log("oracle_result.txt", [
            "reference: solution/reference.patch applied to a clean copy",
            "suite: tests.test_outputs, %d tests, exit_code %d"
            % (count, rc),
            "result: %s" % result,
            "anti_cheat_infrastructure_live: %d tests, exit_code %d"
            % (count_rest, rc_rest),
            "anti_cheat_infrastructure_live_result: %s" % result_rest,
            "fixture: seeded incident replayed, totals %s"
            % json.dumps(totals, sort_keys=True),
        ])
        note(rc == 0 and rc_rest == 0, "reference passes all suites")

        write_log("repro_hashes.txt", [
            "fixture: seeded incident dataset replay",
            "replay_a_sha256: %s" % hashes[0],
            "replay_b_sha256: %s" % hashes[1],
            "identical: %s" % ("yes" if hashes[0] == hashes[1] else "no"),
        ])
        note(hashes[0] == hashes[1], "fixture replay is byte identical")

        alt = stage(tmp, "alt", "alt_impl.patch")
        rc, count, result = run_suite(
            alt, ("tests.test_outputs", "tests.test_anti_cheat",
                  "tests.test_infrastructure",
                  "tests.test_live_integration",
                  "tests.test_api",
                  "tests.test_properties"))
        write_log("alt_impl_result.txt", [
            "alternative: solution/alt_impl.patch applied to a clean copy",
            "strategy: zone heaps, telemetry partition, rational "
            "fare arithmetic, journal counter reconciliation",
            "suite: behavior, anti cheat, infrastructure and live "
            "integration, %d tests, exit_code %d" % (count, rc),
            "result: %s" % result,
        ])
        note(rc == 0, "alternative implementation passes all suites")

    for script, label in (
        ("run_negative_controls.py", "negative controls rejected"),
        ("run_mutants.py", "mutation testing"),
        ("verify_milestones.py", "milestone replay"),
    ):
        proc = subprocess.run(
            [sys.executable, "-B", os.path.join(AUDIT, script)],
            capture_output=True, text=True)
        sys.stdout.write(proc.stdout)
        if proc.returncode != 0:
            sys.stderr.write(proc.stderr)
        note(proc.returncode == 0, label)

    note(compliance_scan(), "compliance scan")

    manifest = os.path.join(AUDIT, "SHA256SUMS")
    if os.path.exists(manifest):
        proc = subprocess.run(["sha256sum", "-c", "audit/SHA256SUMS"],
                              cwd=ROOT, capture_output=True, text=True)
        ok_lines = [line for line in proc.stdout.splitlines()
                    if line.endswith(": OK")]
        print("manifest: %d files OK" % len(ok_lines))
        if proc.returncode != 0:
            sys.stderr.write(proc.stdout)
            sys.stderr.write(proc.stderr)
        note(proc.returncode == 0, "sha256sum -c audit/SHA256SUMS")
    else:
        print("manifest: not present yet, run audit/make_manifest.py")

    if FAILURES:
        print("verify_all: FAIL (%s)" % ", ".join(FAILURES))
        return 1
    print("verify_all: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
