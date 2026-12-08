# Audit trail

Settings > Audit trail (company-wide) and each line's audit view. API: `GET /audit`, `GET /lines/{id}/audit`,
`GET /audit/export.csv`.

## What is recorded
Two sources, both in the `audit_log` table:

| Source | Written by | Contents |
|---|---|---|
| `api` | `api.core.audit.AuditMiddleware`, one row per POST/PUT/PATCH/DELETE | who (user, principal kind), route template (`POST /machines/{machine_id}/loto`), target id, line and machine when known, HTTP status, request id |
| `db` | the `audit_row_change` trigger (migration 0035) | table + verb (`problem_report.approved`, `extraction.confirmed`, `api_key.revoked`, `incident_event.created`, `loto_record.released`, ...), changed column names, a whitelist of small values (status, kind, role, version) |

Never recorded: request bodies, query strings, headers, tokens, free text, configs, hashes. Reads are not
recorded; exports are POSTs so they are.

Tables with the trigger: extraction, improvement proposal status, incident, incident event, incident action,
problem report, API key, HMI view token, HMI setting, alarm map (status), integration, team members,
invites, compliance settings, LOTO template, LOTO record, and from other wave-20 modules (when installed)
SOP, SOP sign-off, PFMEA item, PM task.

## Search and export
Filter by person, line, machine, action prefix, source, date range and text (action, route, target, exact
request id). Newest first, cursor paged. CSV export uses the same filters (100 000 rows max; the
`X-Truncated` header says when it was hit) and neutralises spreadsheet formulas.

## Why it cannot be changed
* Members can only read and append rows for their own company and only as themselves (RLS policies).
* A trigger refuses every UPDATE and DELETE for every role, and TRUNCATE. The two exceptions: a cascade from
  a documented tenant deletion, and the retention purge (service role, never under one year).
* Tested: `test_audit_log_is_append_only_for_every_role`, `test_members_cannot_forge_another_actor`.
