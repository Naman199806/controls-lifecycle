# 261 Bulk without pain

Why: engineers repeat the same edit across 20 PMs, tickets or machines one by one.

Own: DataTable bulk bar additions (backwards-compatible), plus bulk endpoints for the entities below.

1. **Bulk edit** from DataTable selection: assignee, due date, status, priority and tags on tickets and work orders; interval and owner on PMs; criticality on machines. Show a preview of what changes, then apply, with Undo.
2. **Copy line to line:** PM plans, round checklists and stop-reason lists from one line to another. Pick items, show a diff, then copy.
3. **Import from paste:** paste rows from Excel into PM, spares or machines with the 254 mapping, previewed.
4. **Permissions:** every bulk route is in the write inventory, and the rows a user can't edit are skipped and listed.
5. **Tests:** API tests for the bulk routes (partial permission), unit tests for diff and preview, spec `specs/bulk.spec.ts`.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
