# 48 UI: plants, lines, machines and installed base

Own: `apps/web/app/plants/**`, `apps/web/app/lines/**`, `apps/web/app/machines/**`, `apps/web/app/installed-base/**`,
`apps/web/features/plants/**`, `apps/web/features/installed-base/**`, `apps/web/features/storeroom/**`, `apps/web/features/risk/**`, `docs/screenshots/48/**`.

- **Plants list**: cards per plant with line/machine/device counts and a small risk bar (share of EOL + Discontinued).
- **Plant / line page**: PageHeader with Breadcrumbs, Stat tiles, machines as a table (machine, line, devices, worst status, spares coverage).
- **Machine page** (the core screen): header with machine name, line, source files and last import; Stat row (devices, EOL, Discontinued, no spare);
  device table sorted by risk: StatusPill, CatalogNo, description, vendor, slot/address, qty on shelf (spares cell), firmware; row links to /devices/[id].
  Filters: status, vendor, "no spare only"; search by catalog number. Stacked cards below md.
- **Installed base**: same table across all machines, grouped by machine (keep group-by-machine logic), sticky group headers, CSV export button kept.
- Risk summary component restyled with the status colors; it explains in one line how risk is scored.

## Rules for all wave-11 UI briefs
- Read `docs/design-system.md` first. Use the tokens and `components/ui/primitives.tsx`; no raw palette classes in code you touch.
- Stay inside the files you own. Missing primitive → build it in your feature folder, list it under "Promote to components/ui".
- Keep every existing behaviour, API call and mock. This is a redesign, not a rewrite of data logic. Existing tests must still pass.
- Four states on every list (loading skeleton, empty, error, data). Works at 390px. Trust labels per the design doc.
- Screenshots: `docs/screenshots/<brief>/` at 1440×900 and 390×844 (use `npx playwright screenshot` against `npm start` in mock mode). Embed them in the PR body so Naman can review before merge.
- Before finishing, in `apps/web`: `npm run lint`, `npm run build`, `npm test`, `npm run check:api`. All must pass.
