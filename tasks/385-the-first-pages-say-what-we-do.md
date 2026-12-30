# 385 The first pages say what we do, in English and Spanish

Sign-in, the invite and the first setup are the first thing a plant sees. The sign-in page still says "Know which controls parts in your plant are End of Life": one part of the product, from its first weeks. And none of the three has Spanish words, while the floor pages behind them do: an operator who gets an invite on a phone meets English first (found in 384).

1. The sentence on sign-in says what the product does today: it reads the line, says where time is lost and what to do about it, and never writes to a PLC, MES or CMMS. Two short sentences at most, no claim we cannot show in the product, no customer, no number. Put three proposals in the PR and build the plainest.
2. Sign-in, "check your email", the errors of both, invite and all five steps of onboarding: every word through the word files, English and Spanish. Before sign-in the language is the browser's, with a visible switch; after it the person's own setting wins. The choice made at sign-in is kept for the person.
3. The invite says who invited, to which plant, and what happens next, before asking for anything. A used, old or wrong invite says so and what to do.
4. Onboarding asks only what is needed to go on. List each field with what uses it in the PR; one that nothing uses goes away.
5. No sign-up or sign-in rule changes: words and order only. No new request on these pages (384's list and its test stay as they are).
6. Tests: a browser test walks invite to first floor page in Spanish on a phone without meeting an English word; pictures at 390, 768 and 1440 in both languages.

Owns: `app/login`, `app/invite`, `app/onboarding` and their features, their word files. No migration.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
