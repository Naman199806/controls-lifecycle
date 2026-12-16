# 235 Ticket comments and files: prove the round trip on the real stack

Why: the stack spec `tickets-on-server.stack.ts` ("a comment and a file are saved on the server: they survive a reload") fails on and off, and on PR #280 it failed twice in a row:
- `POST /tickets/{id}/comments` returns 201 and the API log shows it;
- the page's next `GET /tickets/{id}` (from `finish()` in `features/tickets/server-store.ts`) leaves a timeline with only the "opened" event, and the comment text is gone;
- earlier runs lost an attached file after reload. That was partly fixed in #280: a file is now linked to its comment by name and time.
Find the real cause and fix it. Don't loosen the spec.

Own: `features/tickets/server-store.ts`, `features/tickets/server-map.ts`, `features/tickets/ticket-page.tsx`, `packages/store/src/store/tickets.py` (comment and event reads), `services/api/src/api/routes/tickets.py`, `routes/ticket_files.py`, and specs and tests under your own names.

1. **Reproduce locally** with the stack (`docs/` has how to run it; Postgres and the auth stand-in). Log the GET body right after the comment POST.
2. **Check every step:**
   - whether `add_comment` writes `ticket_event` in the same transaction the GET reads, and whether the session commits before the response;
   - whether the GET's event query filters something (tenant, kind, struck, edited);
   - whether `fromApi` / the merge at `server-map.ts` (line 109 keeps `prev.activity`) drops server events;
   - whether a slower GET that started before the POST can land after it and overwrite newer state. Make loads ignore stale responses with a request sequence number.
3. **Fix the cause.** Add a unit test for the stale-response guard and an API test: post a comment, then GET returns it.
4. **Run the stack spec 10 times in a row locally;** it must pass 10/10.

Done means: tests, tsc, the stack spec 10/10. Open a normal PR. Keep your report under 200 words.
