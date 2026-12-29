#!/usr/bin/env bash
# Brief 372: a checkout of main beside this one, measured with THIS branch's harness. Writes <dir>/pythonpath, which puts
# main's packages and services ahead of the installed ones.
#   bash scripts/ci/catch_up_base.sh base
set -euo pipefail
base="$PWD/$1"
cp tests/rehearsal/*.py "$base/tests/rehearsal/"
printf '%s:' "$base"/packages/*/src "$base"/packages/integrations/*/src "$base"/services/*/src > "$base/pythonpath"
