"""Shared helpers for audit case runners."""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
IGNORE = shutil.ignore_patterns(".git", "__pycache__", "*.pyc", ".pytest_cache")


def fresh_copy():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="harbor16986-"))
    work = tmp / "repo"
    shutil.copytree(ROOT, work, ignore=IGNORE)
    return tmp, work


def run_tests(work, module=None):
    start = time.time()
    if module:
        cmd = [sys.executable, "-m", "unittest", module, "-v"]
    else:
        cmd = [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=180)
    return proc.returncode, proc.stdout + proc.stderr, round(time.time() - start, 3)


def apply_patch(work, patch_rel):
    proc = subprocess.run([sys.executable, "solution/apply_patch.py", ".", patch_rel],
                          cwd=work, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise RuntimeError("patch failed: " + proc.stdout + proc.stderr)
    return proc.stdout.strip()
