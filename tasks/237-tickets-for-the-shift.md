# 237 Tickets you can run a shift on

Why: tickets are the busiest module (203, 222, 227), but at shift scale they're slow to work with. There are no saved views, no bulk actions, and due dates and SLA aren't shown on the list. @mentions don't reliably notify, and it takes too many taps on a phone. 235 owns the comment and file round trip: don't touch it.

Own: `features/tickets/tickets-view.tsx`, new `features/ticket-views/**`, `features/tickets/bulk.ts`, `services/api/src/api/routes/ticket_views.py`, store module `ticket_views.py`, migration `0237_ticket_views.sql`, and specs and e2e under your own names. Coordinate with 235 under Integration notes if you must touch `ticket-page.tsx`.

1. **Saved views:**
   - Personal and team views (filters, sort, columns), shareable by link.
   - Starter views per department from `docs/departments.md`: "My open", "Due today", "Breaching SLA", "Waiting on me", "This line".
   - Views show only tickets the viewer can open (230).
2. **List columns:** due and SLA state (on time / due soon / late, using 227's SLA timers), age, last update, and the linked stop or machine. Keyboard: `j`/`k` to move, `x` to select, `a` to assign, `l` to label, `e` to close.
3. **Bulk actions:** assign, label, set due date, move to project, close with a reason. One undo for the whole batch. Each change is written to every ticket's timeline.
4. **@mentions:** pick people with the 222 suggester. A mention notifies through 204 at most once per comment, and the mentioned person sees it in Me › Alerts.
5. **Phone:** opening a ticket, commenting with a photo and closing it each take at most 3 taps from the floor phone.
6. **Tests first:** view filters against access, bulk undo, SLA state rules, mention dedupe. Browser specs for views, bulk actions and keyboard. An e2e scenario.

Done means: tests, tsc, your own specs (`--workers=1`, or let CI run them). Open a normal PR. Keep your report under 200 words.
