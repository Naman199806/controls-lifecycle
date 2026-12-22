#!/usr/bin/env bash
# Run a command; on failure try twice more (30 s, then 90 s). For Docker builds, which pull from a registry (brief 320).
for wait in 30 90; do
  "$@" && exit 0
  echo "::warning::'$*' failed, trying again in ${wait} s"
  sleep "$wait"
done
exec "$@"
