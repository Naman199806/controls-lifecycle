# 260 Instant everywhere

Why: spinners after every click make the app feel heavy. 239 added skeletons; writes still wait on the server.

Own: `lib/api/**` (query and mutation helpers) and the pages you convert.

1. **Optimistic writes** with rollback and an inline error on: ticket status and assignee, comment, PM complete, round check, alert ack, project card move, and line book edit.
2. **Prefetch** on hover and focus for sidebar links and list rows; keep the last data while refetching (no blank flash).
3. **Budgets:** add to the perf spec that a status change shows in under 100 ms (mock) and a sidebar click paints in under 300 ms; strict under PERF_STRICT.
4. **No layout shift** from loaded data; reserve space.
5. **Tests:** rollback unit tests; spec `specs/instant.spec.ts` with an artificially slow API showing the change immediately and rolling back on a 500.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
