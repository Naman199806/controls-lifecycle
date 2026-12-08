# 108 Cohesion pass: every part shows its stock, every fault finds its fix

Why: the founder's rule is that everything is cross-integrated. Wherever a part appears we show whether it is on the shelf, and wherever a fault appears we show the OEM's answer and the SOP. Several of these links were left as follow-ups in briefs 91-106. This brief closes them.

This brief OWNS: `apps/web/components/parts/**` (new: `PartChip` with stock badge, bin, qty, lead time, "reserve" link), `apps/web/features/troubleshoot/**`, `apps/web/features/sops/embeds/**` (new), `packages/rules/src/rules/fault_rank.py` (new) + tests, `packages/store/src/store/bulletins.py` (new) + tests, `db/migrations/0041_service_bulletins.sql` (tenant table, RLS: service_bulletin (oem, model, title, url, published, affects part numbers), bulletin_match), `services/worker/src/worker/tasks/bulletins.py` (new) + tests, `services/api/src/api/routes/bulletins.py` (new) + tests, `tests/e2e/test_cohesion.py`, `docs/screenshots/108/**`. You may edit feature components that render part numbers to swap in `PartChip` (list them in the PR).

## Work
1. **PartChip everywhere a part shows**: find a part, selection, incidents and 8D actions, troubleshoot, PM tasks, BOM, sourcing, roadmap, machine Parts tab. Badge: "3 on shelf · B12", "0 on shelf · lead time 6 wk", "discontinued · alternate in stock". One data hook, batched per page (no N+1).
2. **Troubleshoot ranking** (`rules.fault_rank`, deterministic): OEM fault-code entries first, then the plant's own fixes from closed incidents (most recent and most successful first), then manual pages. Each item says why it ranks there.
3. **SOP embeds**: `StartSop` on incident and troubleshoot screens when a fault has an SOP; `MachineSops` list on the machine Knowledge tab.
4. **Service bulletins**: OEM portal and import add bulletins; a nightly job matches them to installed parts and models and raises an alert on the affected machines ("Bulletin: firmware 2.1 fixes fault F214").
5. **Audit**: a test walks every page that shows a part number and fails if it is not a PartChip.

## Done means
Rules tests for ranking order and reasons; store/worker tests for bulletin matching incl. RLS; web tests for PartChip states; e2e: a fault on a machine → OEM fix first, SOP button, spare badge, bulletin alert. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (107-111) owns. Exception: brief 111 owns `services/api/src/api/core/auth.py` this wave.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
