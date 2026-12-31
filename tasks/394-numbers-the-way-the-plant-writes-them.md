# 394 Numbers and dates the way the plant writes them

The spare parts import read a cost of "12,50" as 1,250 until December 31, 2026. A plant in Mexico, Germany or Brazil writes numbers and dates differently in every file, and a wrong one is not refused, it is stored. Each reader has its own small rule for this today (`inventory/storeroom.py`, `workorders/csv_import.py`, `mes/importer.py`, `process/csv_import.py`, documents, the RFQ reader, `apps/web/features/try/stop-log.ts`).

1. List every place that turns a file's text into a number or a date, with what it does today for: `12,50` `1,250` `1.250` `1.250,00` `1,250.00` `1 250,5` `1'250.50` `-3,5` `3,5-` `(12.50)` `05/06/2026` `06.05.26`. The table goes into the PR and into `docs/`.
2. One module in `packages/parser` reads numbers and dates, and every reader uses it. It looks at the whole column first: a column with `12,50` in it says how its `1,250` is meant.
3. When a column can be read both ways, the import does not guess in silence: the preview says "1,250 read as one thousand two hundred fifty" with a switch, and the choice is kept for that file format.
4. A value that fits neither way is a row with a reason, never a zero.
5. The same rules in the browser's stop log reader, checked against the same table of examples, so the two never drift. Run `node apps/landing/scripts/build_try.mjs` after changing it.
6. Files read before: list, per company and read only, the imports whose stored numbers would differ under the new rule, on the page where imports are listed. Change nothing stored by itself.
7. Property-based tests (Hypothesis is already in the repo if `packages/parser` uses it; otherwise plain generated cases): writing a number in any of the styles and reading its column gives the number back.

Owns: `packages/parser`, the import previews, `features/try/stop-log.ts`. No migration unless point 3 needs one: number 0384, compatible for one release.

Done means: tests first, an e2e, tenants stay apart, 390, 768 and 1440 pictures of every page touched, English and Spanish, `npm run lint` in `apps/web` (the design ratchet in `eslint/allowlist.json` may only go down). New API routes need `services/api/tests/inventory/<module>.json`. Words used on one page only go in their own file like `apps/web/messages/kpilive`. Synthetic data only, labelled as sample. Update the matching `map/` card and `CONTEXT.md`. Normal PR; then read CI with gh, fix and push until green, `load` included (a cancelled job is not green; do not wait for `week (7)`). Report under 200 words.
