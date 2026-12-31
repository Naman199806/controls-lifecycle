# 392 The menu shows only what opens

386 walked every page as seven roles. A company owner still sees an Admin section whose tabs answer "Only Racklore staff can open this", and is refused on pages that are about their own company. Decided here (386's open questions 1, 2, 3 and 5):

1. The Admin section and `/admin/*` show only to Racklore staff. A company's people never see the entry, in the sidebar, the search or the phone's More. Opening the address by hand still gives the one plain sentence.
2. A company owner manages their own company's API keys, webhooks, integrations and partner connections: reads and writes follow `company.settings`, which the matrix and the route inventory already name for the writes. Find why the reads are refused (the admin API scope) and fix it on the server. The sales pipeline stays staff only. Secrets are still shown once and never again.
3. Everywhere else the screen follows the server: a manager does not get settings tabs that are refused (AI usage, connections, exports, invites), and `/company` shows only to roles that may read it.
4. Quality can send an improvement idea; "See the ideas" does not show when the list is refused.
5. Tests: a tenant test that owner A never reads, changes or lists owner B's keys, webhooks, integrations or partners, and that an operator, technician, engineer and manager are still refused; the role walk's short list gets shorter, never longer; a test that every sidebar entry a role sees opens for that role.

Owns: `components/shell/nav-items.ts`, `features/access`, the server's checks for the four kinds of page in point 2. No migration. Tell in the PR exactly who may now do something they could not do before.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
