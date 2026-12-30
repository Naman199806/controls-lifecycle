# 386 No page asks for what the person may not see

384 stopped the requests of pages without a session. Signed in, some pages still ask for things the person's role may not read and get refused: an admin's page asks for `/partners` and gets a 403 (found in 384). A refusal nobody sees fills the plant's log, hides a real one, and sometimes leaves an empty box or an error where nothing should be.

1. Measure first: walk every page as each role (operator, technician, engineer, manager, quality, company owner, outside partner) on the real stack and list each answer of 401, 403 and 404 with the page and the part that asked. The list goes into the PR, before and after.
2. A part of a page that needs a permission is not mounted without it. The permission comes from the one place the page guard already uses, never a second list in the browser. The server's check stays exactly as it is and is still what decides.
3. Nothing changes in who may see what. If the walk finds a page a role should see and cannot, or the other way round, write it in the PR as a question; do not change it.
4. A person whose role changes while they work: the parts follow at the next page, without a reload.
5. Tests: the walk stays as a `stack` test and fails on any refused request that is not in a short list with a reason for each.

Owns: `features/access`, the parts of pages the walk finds. Not `app/login`, `app/invite`, `app/onboarding` (385) and nothing in the collector or rules (383). No migration.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
