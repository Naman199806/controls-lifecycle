# 375 Find your page in seconds

The menu lists dozens of pages, and Settings has 26 entries in one column, some of them ours and not the customer's (references, case studies, product analytics). Earlier briefs (103, 141, 173, 178, 183) made roles and a focus mode; read them and the code first. This one takes away, it adds no page.

1. Count first, in the PR: for operator, maintenance, line owner, plant manager and IT, how many menu entries they see today and how many clicks their three commonest tasks take.
2. Each role starts with at most seven entries, chosen by the task and not by the module. Everything else stays one step away under "All pages", which can be searched, and in search. Nothing is deleted, and no link that works today breaks.
3. Settings: groups with plain names, the everyday ones first. What only our own staff uses leaves the customer's settings.
4. A page has one main button. Fix the ones with the same button twice (the API keys page shows "Create API key" two times).
5. On a phone the sample label and the round capture button never cover text or a button.
6. What a person pinned or reordered stays as it is.
7. Tests: for each role a browser test does its three tasks from the home page and fails above three clicks. Keyboard and screen reader order stay right.

Owns: `components/shell`, `features/sidebar-prefs`, the settings menu, the duplicate buttons. No migration.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
