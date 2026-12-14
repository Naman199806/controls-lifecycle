# 203 Tickets, teams and projects saved on the server

Why: 195, 200 and 201 shipped with their API routes, but the web app still keeps tickets, comments, attachments, team settings, routing rules, guest/board links and project views in the browser (`features/tickets/store.ts`, `attachments.tsx`, `features/teams/config-store.ts`, `access-store.ts`, `features/projects/board-store.ts`). Two people in a plant don't see the same ticket. A pilot can't run like that.

Own: those store files and the features that call them (`features/tickets/**`, `features/teams/**`, `features/action-routing/**`, `features/projects/**`), `lib/api/**` only for new client calls, the matching routes in `services/api` (fill gaps, don't rename), `services/worker` for the escalation job, browser specs under your own names. Other agents run in parallel: stay in your files.

1. **One switch, two modes.** Demo/mock mode keeps today's in-browser behaviour (labelled sample). Signed-in mode reads and writes only through the API. No feature may write to localStorage/sessionStorage in signed-in mode except drafts.
2. **Tickets:** list, page, comments (with the 15-minute edit rule enforced on the server), history events, follow/unfollow, restricted visibility enforced on the server (a test proves another user gets 404).
3. **Attachments:** upload to the API's file storage (per tenant, private, size limit 25 MB, images get a resized preview); signed short-lived download links; delete = hide, kept for audit. Phone photo upload retries if the connection drops.
4. **Teams and routing:** teams, members, machine owners per shift, routing rules, escalation settings stored per plant; the routing reason is computed and stored on the server when a ticket is created.
5. **Escalation job:** `services/worker` runs every minute, calls the escalate logic per plant, writes history events and in-app notifications. Idempotent (running twice changes nothing).
6. **Shift board, QR pages, guest links:** served from the server with per-plant tokens; revoke works immediately; guest link expiry enforced on the server.
7. **Projects:** items, views, custom fields, status posts saved via `project_board` routes.
8. **Migration of demo data:** none; signed-in tenants start empty with a "Load sample tickets" button (labelled sample).
9. Tests first: API tests per route incl. permissions and tenant isolation; worker test for escalation idempotency; e2e: two users in one plant see the same ticket, comment, attachment; browser specs for signed-in mode against the API stack.

Done means: API tests, worker tests, web tests, tsc, your specs (one file at a time, `--workers=1`). Normal PR. Report under 200 words.
