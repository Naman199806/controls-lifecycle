# 384 Sign-in asks for nothing else

The first page anyone sees is the sign-in page. Behind it the whole app frame runs: about 45 requests that can only be refused (14 different ones, some up to seven times), every time the page opens, and again for a new person who has no company yet. Seen in the API log of the `stack` job of #472, where three late refusals made `z-from-zero.stack.ts` fail. It slows the first page, fills the plant's log with refusals that hide a real one, and counts towards rate limits.

1. A page without the frame (`PUBLIC_FOLDERS`: sign-in, invite, onboarding, before-visit, screens, guest links and the rest) mounts none of the frame's data: no counters, alerts, permissions, plants, focus, search, live updates. Not "asked and hidden": not asked. The frame's hooks move into a part that is only mounted with the frame.
2. Signed in without a company: only what onboarding itself needs is asked, until the company exists. Then everything loads once, without a reload.
3. Before the session is known, nothing that needs it is sent. When it is known, each thing is asked once: no request of the frame goes out twice for one page. List every request of `/login`, `/onboarding`, `/invite/...` and Home before and after in the PR.
4. What a public page does need keeps working without a session: name them in one list next to the client, each with the page that uses it.
5. The session ending in the middle of work behaves as today (brief 330): back to sign-in, then to the same page, drafts kept.
6. Tests: a browser test counts the requests of each public page and fails on any that is not in the list; the `stack` test that failed watches from the very first page. Speed of the sign-in page before and after (perf spec).

Owns: `components/shell/app-shell.tsx`, the providers in the root layout, `lib/auth`, `lib/api/client.ts`. No migration.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
