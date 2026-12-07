# 51 UI: first-run onboarding, upload and mobile capture

Own: `apps/web/app/onboarding/**`, `apps/web/app/capture/**`, `apps/web/app/upload/**` (new), `apps/web/app/auth/**`,
`apps/web/features/capture/**`, `apps/web/features/ingest/**`, `docs/screenshots/51/**`.

Goal: a new user goes from sign-up to seeing their first risk list in under 5 minutes.
- **Onboarding** as a 3-step flow with a progress indicator: 1) company name, 2) first plant + line (names only), 3) add data: upload a PLC project file or take a nameplate photo.
  Finish lands on the machine page for the imported machine (or /plants if skipped). Skippable steps; state kept if the user refreshes (sessionStorage, try/catch).
- **/upload** (new route, uses existing `features/ingest/upload-view`): large drop zone, accepted formats listed (L5X, AML, GX Works CSV) with one line each,
  pick target plant/line/machine, JobProgress while processing, then a result summary (devices found, EOL/Discontinued counts) with "Open machine" button.
  Add a "Try sample file" button that runs the demo flow in mock mode.
- **/capture** (mobile-first, 390px is the primary design): full-width camera/upload button, shot guide (fill frame, avoid glare), preview, extracted fields as
  editable form clearly labelled "AI suggestion · needs review", then save to a machine. Big tap targets, works one-handed.
- Do not edit `app/page.tsx` (brief 47 owns it).

## Rules for all wave-11 UI briefs
- Read `docs/design-system.md` first. Use the tokens and `components/ui/primitives.tsx`; no raw palette classes in code you touch.
- Stay inside the files you own. Missing primitive → build it in your feature folder, list it under "Promote to components/ui".
- Keep every existing behaviour, API call and mock. This is a redesign, not a rewrite of data logic. Existing tests must still pass.
- Four states on every list (loading skeleton, empty, error, data). Works at 390px. Trust labels per the design doc.
- Screenshots: `docs/screenshots/<brief>/` at 1440×900 and 390×844 (use `npx playwright screenshot` against `npm start` in mock mode). Embed them in the PR body so Naman can review before merge.
- Before finishing, in `apps/web`: `npm run lint`, `npm run build`, `npm test`, `npm run check:api`. All must pass.
