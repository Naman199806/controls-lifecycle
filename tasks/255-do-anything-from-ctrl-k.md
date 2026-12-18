# 255 Do anything from Ctrl+K

Why: the palette (`features/search/command-palette.tsx`) mostly goes places. Engineers want to *do* things without hunting for the page.

Own: `features/search/**`, plus new action files under `features/search/actions/`.

1. **Actions in the palette:** new ticket, log downtime, start a round, open a work order, snooze an alert, add a note to the line book, and assign to me. Each action opens the right 252 form prefilled from the page you're on (line, machine, ticket).
2. **Context first:** on a machine page, its actions rank above global ones. Show a small 'here' group.
3. **Arguments inline:** typing `ticket L3 conveyor jam` prefills the line and title. Parsing is deterministic, from the user's own lines and machines.
4. **Access:** every action respects `useCanOpen` and the permission inventory. Hidden actions never show.
5. **Discoverability:** `?` in the palette lists the shortcuts. Each page's main action shows its shortcut in its tooltip.
6. **Tests:** ranking and parsing unit tests; spec `specs/palette-actions.spec.ts` (create a ticket from Ctrl+K on a machine page, phone 390 too).

Done means: your own unit tests, tsc, lint (the design ratchet in `eslint/allowlist.json` may only go down), your own browser spec with `--workers=1`. Use the 248 tokens, 249 charts, 250 DataTable and 252 form kit. Read the existing feature first and improve it; do not build a second one. Normal PR, report under 200 words.
