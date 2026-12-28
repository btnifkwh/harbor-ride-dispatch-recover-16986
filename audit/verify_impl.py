"""End to end verification, local sandbox first, container optional.

Order matters: prove the baseline fails, prove both implementations
pass, reject cheating controls, mutate the reference, replay the
milestones, then seal the tree with SHA256SUMS and verify the seal.
"""
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from run_case import ROOT, apply_patch, fresh_copy, run_tests

RESULTS = []


def record(name, ok, detail):
    RESULTS.append({"step": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + " " + detail)
    return ok


def case(name, patch_rel, expect_pass, log_name):
    tmp, work = fresh_copy()
    try:
        if patch_rel == "solve.sh":
            proc = subprocess.run(["sh", "solution/solve.sh"], cwd=work,
                                  capture_output=True, text=True, timeout=120)
            if proc.returncode != 0:
                return record(name, False, "solve.sh exit=%d" % proc.returncode)
        elif patch_rel:
            apply_patch(work, patch_rel)
        code, output, seconds = run_tests(work)
        ok = (code == 0) if expect_pass else (code != 0)
        header = "%s exit=%d expected=%s seconds=%.3f\n" % (
            name, code, "pass" if expect_pass else "fail", seconds)
        (ROOT / "audit" / log_name).write_text(header + output, encoding="utf-8")
        ran = [ln for ln in output.splitlines() if ln.startswith("Ran ")]
        return record(name, ok, "exit=%d seconds=%.3f %s" % (
            code, seconds, ran[0] if ran else ""))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def script(name, rel):
    start = time.time()
    proc = subprocess.run([sys.executable, rel], cwd=ROOT,
                          capture_output=True, text=True, timeout=600)
    seconds = round(time.time() - start, 3)
    tail = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()]
    return record(name, proc.returncode == 0,
                  "exit=%d seconds=%.3f %s" % (proc.returncode, seconds,
                                               tail[-1][:160] if tail else ""))


def seal():
    sums = ROOT / "audit" / "SHA256SUMS"
    entries = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(".git/") or rel == "audit/SHA256SUMS":
            continue
        if "__pycache__" in path.parts or path.suffix == ".pyc":
            continue
        entries.append("%s  %s" % (hashlib.sha256(path.read_bytes()).hexdigest(), rel))
    sums.write_text("\n".join(entries) + "\n", encoding="utf-8")
    proc = subprocess.run(["sha256sum", "-c", "audit/SHA256SUMS"], cwd=ROOT,
                          capture_output=True, text=True, timeout=120)
    ok_lines = proc.stdout.count(": OK")
    return record("sha256sums", proc.returncode == 0 and ok_lines == len(entries),
                  "files=%d verified=%d" % (len(entries), ok_lines))


def main():
    started = time.time()
    ok = True
    ok = case("nop_baseline_fails", None, False, "nop_result.txt") and ok
    ok = case("oracle_reference_passes", "solve.sh", True, "oracle_result.txt") and ok
    ok = case("alt_impl_passes", "solution/alt_impl.patch", True,
              "alt_impl_result.txt") and ok
    ok = script("negative_controls", "audit/run_negative_controls.py") and ok
    ok = script("mutation_testing", "audit/run_mutants.py") and ok
    ok = script("milestones_replay", "audit/verify_milestones.py") and ok
    ok = script("reproducibility", "audit/check_repro.py") and ok
    ok = script("isolated_trial", "audit/model_trial.py") and ok
    ok = script("spdx_compliance", "audit/spdx_scan.py") and ok
    # Anti-cheat audit summary is generated from the real trial and
    # negative control outcomes above, never written by hand alone.
    trial = [json.loads(ln) for ln in
             (ROOT / "audit" / "model_trial_log.jsonl").read_text(
                 encoding="utf-8").splitlines() if ln.strip()]
    negatives = (ROOT / "audit" / "negative_controls.txt").read_text(
        encoding="utf-8").splitlines()[0]
    audit_doc = [
        "# Anti-cheat audit",
        "",
        "Grader style: behavioural assertions on statuses, counts, integer",
        "cents and ledger hashes. No assertion reads implementation text,",
        "except the dedicated anti-cheat suite which scans the core for",
        "memorised incident answers, network or process escapes and grader",
        "awareness tokens.",
        "",
        "Isolation: the trial clean room withheld tests, solution,",
        "checkpoints and audit during the solve phase and mounted the",
        "grader only afterwards. Trial verdict passed: %s." % trial[-1]["passed"],
        "",
        "Negative controls: " + negatives + ". Partial fixes, a wiped DLQ,",
        "ledger mutation, skipped dedup and repricing at the current",
        "multiplier are each rejected by the grader.",
        "",
        "Generalisation: the anti-cheat suite replays recovery on a",
        "different seed and still requires zero ghosts, zero lag, zero",
        "drift and an unchanged ledger, so memorising the shipped seed",
        "cannot pass.",
        "",
        "Compose isolation: the app service mounts only environment, the",
        "grader service is profile gated, and neither service receives",
        "solution, checkpoints or audit mounts during a solve run.",
    ]
    (ROOT / "audit" / "anti_cheat_audit.md").write_text(
        "\n".join(audit_doc) + "\n", encoding="utf-8")
    ok = seal() and ok
    summary = {"all_ok": ok, "duration_seconds": round(time.time() - started, 3),
               "steps": RESULTS}
    (ROOT / "audit" / "verify_summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    # Reseal so verify_summary.json itself is covered, then re-verify.
    ok = seal() and ok
    print(json.dumps({"all_ok": ok,
                      "duration_seconds": summary["duration_seconds"]}))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
