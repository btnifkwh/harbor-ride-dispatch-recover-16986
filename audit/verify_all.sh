#!/bin/sh
# Verification entrypoint. Works from a clean checkout and
# inside the pinned container image with locked drivers.
set -eu
export PYTHONDONTWRITEBYTECODE=1
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"
exec python3 -B audit/verify_all.py
