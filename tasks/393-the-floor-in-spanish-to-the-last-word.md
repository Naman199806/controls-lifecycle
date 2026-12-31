# 393 The floor in Spanish, to the last word

385 did the first pages. A technician working in Spanish still meets English: the Alerts page's cards and texts, the "usually used by" banner, "Take the tour" and its steps, "Me" in the sidebar. About 600 screen files still hold English text in the code; most are pages for engineers and managers and are not for this brief.

1. Measure first: walk every page an operator and a technician can open, in Spanish, on the stack and in the sample, and list each text on screen that is not in the Spanish words, not data somebody typed and not a name (machine, part, product). The list goes into the PR, before and after.
2. Translate all of it: titles, buttons, empty states, errors, hints, `aria-label`, dates and numbers. Formal address ("su", never "tu"), the plant words of `docs/spanish-review.csv`.
3. Words used on one page only load with that page (see `lib/i18n/ophome.ts`); no page's first load grows by more than 1 kB.
4. The tour in Spanish: its steps load with `features/tour/tour-running.tsx`, so their Spanish does too.
5. Tests: the walk stays as a browser test and fails on a new English text on those pages. A second, cheap test counts screen files with English in the code; the number may only go down.

Add each new text to the sheet for the Spanish-speaking reviewer. Owns: the texts of the pages the walk finds, `features/tour` texts, `role-banner`. Not `nav-items.ts` (392), nothing in `apps/landing` (389). No migration, no server change.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
