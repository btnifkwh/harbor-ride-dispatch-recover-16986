#!/bin/sh
# Apply a solution to the task workspace.
# Default: the reference implementation.  ALT=1 selects the
# alternative implementation, which reaches the same contract by
# a different engineering route.
#
# Usage:
#   bash solution/solve.sh
#   ALT=1 bash solution/solve.sh
#   bash solution/solve.sh /path/to/workspace-copy
#   ALT=1 bash solution/solve.sh /path/to/workspace-copy/environment
#
# With no argument the workspace containing this script is
# patched.  With a path argument that copy is patched instead;
# the path may name the copy root or its environment directory.
# Applies a patch to a workspace copy with the shipped applier.
set -eu
SCRIPT_ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
if [ "$#" -ge 1 ]; then
    case "$1" in
        /*) TARGET=$1 ;;
        *) TARGET=$(pwd)/$1 ;;
    esac
else
    TARGET=$SCRIPT_ROOT
fi
if [ -d "$TARGET/app" ] && [ ! -d "$TARGET/environment/app" ]; then
    TARGET=$(dirname -- "$TARGET")
fi
if [ "${ALT:-0}" = "1" ]; then
    python3 "$SCRIPT_ROOT/solution/apply_patch.py" \
        "$SCRIPT_ROOT/solution/alt_impl.patch" "$TARGET"
    echo "solve: alternative patch applied"
else
    python3 "$SCRIPT_ROOT/solution/apply_patch.py" \
        "$SCRIPT_ROOT/solution/reference.patch" "$TARGET"
    echo "solve: reference patch applied"
fi
