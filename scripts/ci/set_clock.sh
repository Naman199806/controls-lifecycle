#!/usr/bin/env bash
# Move the CI runner's clock (brief 320). Docker containers share it, so Postgres agrees with the tests.
#   set_clock.sh 23:59:00    today (the day of the first call) at that UTC time
#   set_clock.sh restore     back to the real time
# Only on a throwaway CI runner: it refuses to run anywhere else.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = "true" ] || { echo "only on a CI runner"; exit 1; }
state="${RUNNER_TEMP:?}/real-clock"
uptime_s() { cut -d. -f1 /proc/uptime; }
if [ "$1" = "restore" ]; then
  [ -f "$state" ] || exit 0
  read -r real up < "$state"
  sudo date -u -s "@$((real + $(uptime_s) - up))"
else
  [ -f "$state" ] || echo "$(date +%s) $(uptime_s)" > "$state"
  read -r real up < "$state"
  sudo timedatectl set-ntp false
  sudo date -u -s "$(date -u -d "@$real" +%F) $1"
fi
