#!/bin/sh
# Reference recovery: apply the reviewed patch to the incident baseline.
# Idempotent guard: a second run detects the fixed marker and exits 0.
set -eu
cd "$(dirname "$0")/.."
if grep -q "quarantining corrupt ones" environment/app/recovery.py; then
  echo "reference recovery already applied"
  exit 0
fi
python3 solution/apply_patch.py . solution/reference.patch
python3 -m environment.app.cli
