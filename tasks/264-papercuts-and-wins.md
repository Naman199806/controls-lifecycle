# 264 Papercuts and wins

Why: the people using it daily should be able to flag friction in seconds and see their own progress. Never rank people.

Own: new `features/papercuts/**` and `features/my-wins/**`, plus their API.

1. **Papercut button** (shell menu, plus `Shift+?`): one line of text, with the page, the role and an optional screenshot of the app area captured automatically. It goes to an admin Papercuts list (DataTable) with status. The reporter sees replies in their inbox. No customer data in screenshots from `customer-data/`; mask inputs.
2. **My wins** on the Me hub: what *you* closed this week (tickets, PMs, rounds, fixes), and downtime minutes recovered on your lines with the 262 explanation. Personal only: no leaderboard, no comparison, and not visible to managers unless the person shares their one-pager.
3. **Small moments:** a short, calm confirmation when a fix verifies or a goal is hit. No confetti spam, and it respects reduced motion.
4. **Tests:** API and permission tests (wins visible only to self), spec `specs/papercuts-wins.spec.ts`.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
