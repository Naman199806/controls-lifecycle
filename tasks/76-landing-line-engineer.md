# 76 Landing page: the AI line engineer

Why: the product direction is now "the AI line engineer": it knows every asset, troubleshoots anything, watches KPIs and process, and proposes improvements with cost and payback.

Own: `apps/landing/**`, `docs/screenshots/76/**`. Use `.claude/skills/ui-ux-pro-max` for new sections; keep the current look; Lighthouse ≥ 95.

- Hero: "The AI line engineer for your plant." Subhead: knows every machine and part, troubleshoots faults with your manuals, tracks your line's KPIs, and tells you what to fix or automate next, with the cost and the payback.
- A capabilities section (6 cards): Every asset and part (lifecycle, spares) · Troubleshooting with your manuals and history · PLC, robot and MES data · Line KPIs and top losses · Improvement and automation proposals with ROI · Parts and sensor sourcing. Mark the last two "coming soon" honestly.
- Keep the animated hero; add a third scene: a downtime Pareto turning into a proposed fix with payback.
- Trust section stays (read-only, cited, people approve, fixed calculators for money numbers). FAQ adds "Does it connect to our PLCs or MES?" (exports today, read-only connector later).
- No invented numbers or customers. Waitlist unchanged.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
