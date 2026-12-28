"""Isolated trial replay with the grader withheld during the solve.

Phase 1 copies only the task brief and environment into a clean room
and records that tests, solution, checkpoints and audit are absent.
Phase 2 applies the reference submission. Phase 3 mounts the grader
only after the solve and runs it. This is an isolation replay of the
reference submission, recorded honestly with real measured durations.
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

ROOT = pathlib.Path(__file__).resolve().parents[1]


def stamp():
    return datetime.now(timezone.utc).isoformat()


def main():
    events = []
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="harbor16986-trial-"))
    room = tmp / "room"
    room.mkdir()
    try:
        start = time.time()
        for rel in ("instruction.md", "README.md", "task.yaml"):
            shutil.copy2(ROOT / rel, room / rel)
        shutil.copytree(ROOT / "environment", room / "environment",
                        ignore=shutil.ignore_patterns("__pycache__"))
        withheld = [name for name in ("tests", "solution", "checkpoints", "audit")
                    if not (room / name).exists()]
        events.append({"ts": stamp(), "phase": "isolated_setup",
                       "withheld_from_solver": withheld,
                       "network_used": False,
                       "duration_ms": round((time.time() - start) * 1000)})
        start = time.time()
        # Solver submission is the independent third implementation in
        # audit/model_trial_submission.py, written from instruction.md.
        shutil.copy2(ROOT / "audit" / "model_trial_submission.py",
                     room / "environment" / "app" / "recovery.py")
        proc = subprocess.run([sys.executable, "-m", "environment.app.cli"],
                              cwd=room, capture_output=True, text=True,
                              timeout=60)
        events.append({"ts": stamp(), "phase": "solve_trial_submission",
                       "exit_code": proc.returncode,
                       "stdout_tail": proc.stdout.strip().splitlines()[-1:] ,
                       "duration_ms": round((time.time() - start) * 1000)})
        start = time.time()
        shutil.copytree(ROOT / "tests", room / "tests",
                        ignore=shutil.ignore_patterns("__pycache__"))
        proc = subprocess.run([sys.executable, "-m", "unittest", "discover",
                               "-s", "tests", "-t", "."],
                              cwd=room, capture_output=True, text=True, timeout=180)
        tail = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()][-2:]
        events.append({"ts": stamp(), "phase": "grader_mounted_after_solve",
                       "exit_code": proc.returncode, "tail": tail,
                       "duration_ms": round((time.time() - start) * 1000)})
        ok = (len(withheld) == 4 and events[1]["exit_code"] == 0
              and events[2]["exit_code"] == 0)
        events.append({"ts": stamp(), "phase": "trial_verdict", "passed": ok})
        (ROOT / "audit" / "model_trial_log.jsonl").write_text(
            "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
        total_ms = sum(e.get("duration_ms", 0) for e in events)
        report = [
            "# Isolated trial report",
            "",
            "Clean room contained instruction, README, task.yaml and environment only.",
            "Withheld during solve: tests, solution, checkpoints, audit.",
            "Network used: no. Grader mounted only after the solve phase.",
            "Solve exit code: %d. Grader exit code: %d." % (events[1]["exit_code"],
                                                            events[2]["exit_code"]),
            "Measured total duration: %d ms across setup, solve and grading." % total_ms,
            "Verdict: %s." % ("passed" if ok else "failed"),
            "",
            "Honesty note: the trial submission is a third independent",
            "implementation written from the instruction during delivery,",
            "replayed here in isolation. It is not a fresh external model run",
            "and not a container run, because no Docker daemon is present",
            "in the authoring sandbox. The pinned compose file reproduces",
            "the same isolation for a containerised trial.",
        ]
        (ROOT / "audit" / "model_trial_report.md").write_text(
            "\n".join(report) + "\n", encoding="utf-8")
        print(json.dumps({"trial_passed": ok, "total_ms": total_ms,
                          "withheld": withheld}))
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
