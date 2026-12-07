# 49 UI: device page, verdicts, migration plan, copilot

Own: `apps/web/app/devices/**`, `apps/web/features/migration/**`, `apps/web/features/verdict/**`, `apps/web/features/copilot/**`, `docs/screenshots/49/**`.

- **Device page**: header with CatalogNo (large), description, vendor, StatusPill, where it is installed (machine/line/slot links), spares on shelf.
  Tabs or sections: Overview, Lifecycle (status history + source citations), Replacement, Migration plan, Ask.
- **Lifecycle**: each fact shows its source (doc/web page link, date checked). Confirmed facts vs "AI suggestion · needs review" visually distinct.
- **Replacement**: candidate parts as cards. The rules-engine verdict is shown as "Rule verdict: Compatible / Not compatible / Needs review" with the cited rule and source.
  Default and unknown = Needs review. Any AI explanation sits below, labelled as AI. Never show "compatible" from AI.
- **Migration plan**: rendered markdown in a readable document column (max ~72ch), step list with effort/risk badges, print-friendly CSS (`@media print`), Copy as markdown button.
- **Ask (copilot)**: chat panel scoped to this device; answers show citations; clear disclaimer line in muted text.

## Rules for all wave-11 UI briefs
- Read `docs/design-system.md` first. Use the tokens and `components/ui/primitives.tsx`; no raw palette classes in code you touch.
- Stay inside the files you own. Missing primitive → build it in your feature folder, list it under "Promote to components/ui".
- Keep every existing behaviour, API call and mock. This is a redesign, not a rewrite of data logic. Existing tests must still pass.
- Four states on every list (loading skeleton, empty, error, data). Works at 390px. Trust labels per the design doc.
- Screenshots: `docs/screenshots/<brief>/` at 1440×900 and 390×844 (use `npx playwright screenshot` against `npm start` in mock mode). Embed them in the PR body so Naman can review before merge.
- Before finishing, in `apps/web`: `npm run lint`, `npm run build`, `npm test`, `npm run check:api`. All must pass.
