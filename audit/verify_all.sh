#!/bin/sh
# Single verification entrypoint.
# Local sandbox (no Docker required):  bash audit/verify_all.sh
# Containerised replay:                docker compose --profile grade run --rm grader
# Clean teardown afterwards:           docker compose down -v --remove-orphans
set -eu
cd "$(dirname "$0")/.."
python3 audit/verify_impl.py
