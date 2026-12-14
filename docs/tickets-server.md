# Tickets, teams and projects on the server (brief 203)

Signed in (the web app has `NEXT_PUBLIC_INGEST_URL` set) every ticket, comment, file, team setting, routing rule, board link and
project board is read and written through the API: two people in one plant see the same record. Demo mode (no API) keeps the
in-browser behaviour, labelled sample. One switch, `SERVER_MODE` in `apps/web/features/tickets/server-store.ts`; nothing in
signed-in mode is written to localStorage or sessionStorage (filters, sort and saved views last for the visit only).

New for 204 (notifications) and 206 (floor phone app): these routes are stable, additive and covered by tests.

## Routes added

| Route | What |
|---|---|
| `POST /tickets/{id}/files?name=&your_name=&upload_id=` | One file as the raw request body (`Content-Type` = its type), up to 25 MB (`TICKET_FILE_TOO_LARGE`, 422). A picture also gets a 1024 px JPEG copy. Stored in the document store under `tickets/<tenant>/<ticket>/`, private per tenant. Returns the ticket. **A retry with the same `upload_id` (8 to 80 chars) returns the ticket without a second copy**: a phone that lost its connection resends the same id. |
| `GET /ticket-attachments/{id}/link?preview=` | `{url, expires_at, name, mime}`: a 5 minute link to the bytes (or the phone-size copy). Ask each time a file is shown; never keep it. |
| `GET /public/ticket-files/{token}` | The bytes for a valid, unexpired link. No login: the signed token is the access. Pictures inline, everything else a download. 404 for bad or expired tokens. |
| `DELETE /ticket-attachments/{id}?your_name=` | Remove = hide. The row and bytes stay for audit; the file stops listing and downloading. Whoever added it, or an admin. |
| `POST /plants/{plant_id}/tickets/samples` | "Load sample tickets": four made-up tickets labelled `sample`; a second call adds nothing. |
| `PUT /tickets/{id}/following`, `GET /ticket-notices`, `POST /ticket-notices/read` | Unchanged (195); the web app now uses them. |

## Changed (additive)

* `POST /plants/{plant_id}/tickets` has `auto_route` (default **true**): with no `team` and no `assignees` the server routes the ticket
  (kind, fault code, machine, shift -> team -> person), stores the reason in `routing.reason` and writes a "Routed to" history line.
  Send `auto_route: false` for the old behaviour. A plant of another tenant is a 404 (it was not checked before).
* Ticket detail and list rows carry `team_id` and `routing` (the stored reason, target, accepted_by, escalation level). Detail also
  carries `signoffs` and each timeline event has `by_id` (null for the system and for guests).
* Hidden files are not counted in `attachment_count`.

## Worker

`worker.escalate_tickets` (`services/worker/src/worker/jobs_escalation.py`) runs every minute from beat. For each plant with an open,
routed, high or urgent ticket nobody accepted it calls `store.routing.escalate_due`: backup, then lead, then line owner, once per
escalation window. It writes the history line (by "Racklore") and an in-app notice to the person it climbed to. Idempotent: a ticket
moves up only when its next level is due, and a plant is worked by one run at a time (`pg_try_advisory_xact_lock`). No email, SMS or
chat from here: 204 sends those and can read the same `ticket_notice` rows. No LLM.

## Configuration

* `FILE_LINK_SECRET` signs download links (falls back to `SUPABASE_JWT_SECRET`; with neither, the file routes answer 503).
* `DOCUMENT_STORE=local|s3` and `DOCUMENT_ROOT` / `S3_*` pick where the bytes live (`jobqueue.get_documents`).

## Limits worth knowing

* A link issued before a file was hidden still works until it expires (at most 5 minutes).
* Shift-board and guest tokens are per plant, stored hashed, shown once; revoking stops them at once; guest links expire
  (1 to 14 days) and the server refuses an expired one. Restricted tickets never show on the board or a guest link.
* Machine owners can be set and changed but not removed through the API yet (no delete route); saved views for the ticket list are not
  stored on the server yet (they last for the visit).
