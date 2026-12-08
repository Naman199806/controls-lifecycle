# 90 One product, not twenty features: cross-integration pass

Why: every feature was built in its own lane. A part appears on Select a part, troubleshoot answers, retrofit BOMs, CAD parts, proposals, the device page and spares, each with different context. The plant manager's first question about any part is "do we have one, and is it still made?" That answer must be the same, everywhere, one click from the next step. Founder's rule: everything cohesive and cross-integrated.

Own (this brief may edit these existing files; keep changes surgical and keep their tests green):
`packages/store/src/store/availability.py` (new: one query for stock across storerooms + installed base + lifecycle for a list of catalog numbers) + tests, `services/api/src/api/routes/availability.py` (new: `POST /parts/availability` {catalog_numbers, plant_id?} -> per part: on_shelf by storeroom/plant with location, total, other plants' stock, installed on (machines), lifecycle status + source, spare policy min/max if set, lead time if known) + tests,
`apps/web/features/parts/**` (new: `PartAvailability` component + hook, compact and full variants), `apps/web/components/shell/**` (nav order/grouping only), `apps/web/features/machines/machine-tabs.tsx` (new shared MachineTabs) and `apps/web/features/lines/line-tabs.tsx` (new shared LineTabs),
and these existing views to adopt the shared pieces: `apps/web/features/{selection,troubleshoot,retrofit,cad,proposals,spares,manuals,process,kpis,live,line-assistant,robots}/**`, `apps/web/app/machines/[id]/**`, `apps/web/app/lines/[id]/**`, `apps/web/app/devices/**`, `apps/web/components/dashboard/**`,
`tests/e2e/test_cross_integration.py`, `tests/browser/specs/cross-integration.spec.ts` (new), `docs/integration-map.md` (new), `docs/screenshots/90/**`.

1. **Part availability everywhere** (`PartAvailability`): wherever a catalog number is shown as something to buy, install or replace, show: "3 in Storeroom A (bin 12)" / "None in stock: 10-day lead time" / "2 at Akron plant" and installed-on machines, plus the lifecycle pill with its source. Zero stock is shown explicitly, never hidden. Apply to: Select a part results (every card, not just top tile), troubleshoot "parts that may be needed", retrofit BOM, CAD part BOM line, improvement proposal parts, manual spare parts, device page, spares page rows. One API call per screen (batch), cached per page.
2. **Next step from every part**: actions on the component: "Find alternative" (opens Select a part prefilled with the catalog number's specs and plant), "See spares" (spares page filtered), "Check replacement" (existing rule verdict), "Add to work order". Same labels everywhere.
3. **Machine hub**: one shared `MachineTabs` used on every machine sub-page: Overview, Troubleshoot, Incidents (link only; brief 88 builds the page), Process, Live, Retrofit, Parts (CAD), Manuals. Replace the ad hoc eyebrow links. Each tab shows a small count badge where cheap (open incidents, flags, open actions).
4. **Line hub**: shared `LineTabs`: Machines, KPIs, Live, Improvements, Ask.
5. **Deep links that prefill** (small changes in the owning features): troubleshoot `?code=`, proposals `?loss=`, select `?plant=&catalog=&from=troubleshoot|retrofit|proposal`, cad `?machine=`, spares `?catalog=`. Every cross-feature link in the app uses them; list them in `docs/integration-map.md`.
6. **Dashboard as the morning view**: faulted machines now (live), top loss this week (KPIs), top opportunity (proposals), open action items count (link), parts at risk with no spare (existing). Each tile links to the filtered page.
7. **Consistency sweep**: same names for the same thing across screens (pick: "Storeroom", "On the shelf", "Lifecycle", "Rule verdict", "AI suggestion · needs review"); manufacturer names in full; one empty-state style.
8. **Tests**: e2e scenario walks one story across features via the API (troubleshoot answer -> part -> availability -> alternative via selection -> proposal -> retrofit BOM shows the same stock numbers). Browser spec checks the availability component renders the same numbers on Select a part, troubleshoot and spares for the same part.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file brief 88 or 89 owns (incidents, problem reports).
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
