# Synthetic checks (brief 279)

A robot user signs in every 5 minutes, opens the top 5 pages (home, line live view, connections, alerts, plants and
lines), checks each page answers and the data behind it is fresh (newer than 15 minutes), reports the run to
`/admin/health` and e-mails the internal team when something fails. Standard library only; read-only toward the plant.

## Set up
1. Create a **robot user** in a pilot tenant with read access (a real login, synthetic name, no admin). Pick the pilot line to watch.
2. Create an **operator key** with the `admin` scope so the checker can post its runs (`SYNTHETIC_REPORT_TOKEN`).
3. Set the environment:

| Variable | Meaning |
|---|---|
| `SYNTHETIC_API_URL` | API base, e.g. `https://api.example.com` |
| `SYNTHETIC_WEB_URL` | Web base; leave empty to skip the "page opens" checks |
| `SYNTHETIC_AUTH_URL` | Auth provider base (Supabase: `https://<project>.supabase.co/auth/v1`) |
| `SYNTHETIC_ANON_KEY` | The provider's public (anon) key |
| `SYNTHETIC_EMAIL`, `SYNTHETIC_PASSWORD` | The robot user |
| `SYNTHETIC_LINE_ID` | The pilot line to check |
| `SYNTHETIC_REPORT_TOKEN` | Operator key (admin scope) |
| `SYNTHETIC_SMTP_HOST`, `SYNTHETIC_ALERT_TO` (+ `_FROM`, `_PORT`, `_USER`, `_PASSWORD`) | Optional: a mail relay the team already has. Without them the alert is printed and appended to `SYNTHETIC_ALERT_LOG` (stub) |

4. Run it every 5 minutes: `python ops/synthetic/checker.py --every 300` (a service or a scheduled task), or `python ops/synthetic/checker.py` from cron.
   The exit code is 1 when a check fails.

## Alerts
First failure: one e-mail. Still failing: another every 30 minutes. Recovered: one "recovered" e-mail. State is in `SYNTHETIC_STATE`
(default `ops/synthetic/.state.json`, not committed). Messages hold check names and fixed text, never a response body or a token.

## When it fails
`/admin/health` shows the run. Then follow the matching runbook in `docs/runbooks/incidents/`. If the checker itself goes quiet,
`/admin/health` flags "No run for over 15 minutes" (runbook 10).
