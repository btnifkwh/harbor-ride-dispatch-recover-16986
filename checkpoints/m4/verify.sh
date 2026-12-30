#!/bin/sh
# Checkpoint m4 verification. Runs the compliance scan and the
# m4 checkpoint check into a temporary directory so no sealed
# file is rewritten and no bytecode is left behind.
set -u
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
cd "$ROOT"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT INT TERM
python3 -B audit/compliance_scan.py --out-dir "$TMP" > "$TMP/compliance.out" 2>&1
code=$?
cat "$TMP/compliance.out"
if [ "$code" -ne 0 ]; then
    echo "checkpoint m4: FAIL compliance scan"
    exit 1
fi
python3 -B audit/checkpoint_check.py m4 --out-dir "$TMP" > "$TMP/check.out" 2>&1
code=$?
cat "$TMP/check.out"
if [ "$code" -ne 0 ]; then
    echo "checkpoint m4: FAIL checkpoint check"
    exit 1
fi
echo "checkpoint m4: PASS"
