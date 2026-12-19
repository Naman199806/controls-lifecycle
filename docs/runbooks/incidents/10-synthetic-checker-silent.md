# Incident 10: the synthetic checker or its alerts went quiet

Game-day scenario: `checker_silent`

## Symptom
`/admin/health` says "No run for over 15 minutes: the checker itself may be down", or a plant had a problem and we got no alert e-mail.

## Detect
- `/admin/health` Synthetic card (stale after 15 minutes: three missed runs).

## Checks
1. Is the checker process running (`ops/synthetic/README.md`)? It runs every 5 minutes.
2. Can it reach the API and post (`POST /admin/health/synthetic`)? Its report key needs the admin scope.
3. Is the alert hook a stub? With no SMTP settings it prints and writes to the alert log file only: look there for the message that "was not sent".
4. Alerts are sent on the first failure, repeated every 30 minutes, and once on recovery. A failure that never alerted may have started before the state file was created: delete the state file and run once.

## Fixes
1. Restart the checker; confirm a new run shows on `/admin/health` within 5 minutes.
2. Key problem: issue a new operator key and update `SYNTHETIC_REPORT_TOKEN`.
3. No real e-mail: set `SYNTHETIC_SMTP_HOST` and `SYNTHETIC_ALERT_TO` for a relay the team already has (no new paid service).
4. Run the game-day script (`python ops/gameday.py`) to prove detection and alerting end to end.

## Escalate
Checker runs and reports but the alert never reaches a person: fix the relay before the next pilot day.
