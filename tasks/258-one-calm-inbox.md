# 258 One calm inbox

Why: alerts, mentions, assignments, approvals and reports arrive in different places. `features/notifications/inbox-*` exists but has no done, snooze or grouping.

Own: `features/notifications/**` and the inbox API in `services/api` for it.

1. **Done and Snooze** (1 h, end of shift, tomorrow, pick a time) on every item, with keyboard `e` and `s`, and swipe on phone.
2. **Group** repeats ('Line 3 jam ×6 since 7:10'), and group by line.
3. **Quiet hours and off-shift:** follow the user's shift. Only safety and critical-severity items break through, and they say why.
4. **Daily digest** option instead of each item, using the existing digest view.
5. **Counts:** the bell shows only what needs you, not FYI.
6. **Tests:** grouping and quiet-hours unit tests, API tests for done/snooze, permission inventory entries, spec `specs/calm-inbox.spec.ts`.

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
