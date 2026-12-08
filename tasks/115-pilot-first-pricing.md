# 115 Pilot-first, per-line pricing, security pack and integrator program: the commercial side of the pilot

Why: the buyer panel (20 simulated plant buyers, Dec 2026) said no to $12,000 per plant on a cold pitch, but half would take a free 30-day trial on one line. The blockers were trust (proof on their own line, a security review, "will you exist next year"), budget timing, and wanting a referral from their system integrator. The acceptable price range topped out near $12,000 a year, with $5,000 called a bargain and $9,000 "getting expensive". This brief turns that into the product's commercial path. It does not handle payments.

This brief OWNS: `packages/rules/src/rules/pricing.py` (new: plan and quote math, deterministic) + tests, `packages/store/src/store/plans.py` (new) + tests, `db/migrations/0047_plans.sql` (tenant tables, RLS: plan (kind: pilot | line | plant, lines, start, end, status), pilot_criteria (criterion, target, met, evidence), quote (lines, amount, valid until, pdf ref), referral (integrator, plant, status)), `services/api/src/api/routes/plans.py` (new) + tests, `apps/web/app/settings/plan/**` (new), `apps/web/features/plans/**` (new), `apps/landing/**` (pricing, security and integrator pages; keep the existing style), `docs/commercial/**` (new), `tests/e2e/test_plans.py`, `docs/screenshots/115/**`.

## Work
1. **Plans** (`rules.pricing`): Pilot (one line, 30 days, free, success criteria agreed up front); Line (price per line per year, first line at a set price, each extra line cheaper); Plant (all lines, capped). Prices live in one config file so the founder can change them; start with first line $6,000 a year, extra lines $3,000, plant cap $12,000, marked as "to test with design partners".
2. **Pilot success criteria in the app**: at pilot start the plant picks 2-3 criteria from a list (for example "flags at least N discontinued parts with no spare", "cuts MTTR on repeat faults", "every cited rung checks out"). Brief 107's tracker fills in evidence; a person confirms each one. Day 25: a one-page "pilot results" PDF for the budget holder.
3. **Quote and order form**: from the pilot results, generate a quote PDF (plan, lines, price, start date that can sit in next year's budget, valid 60 days) and an order form to sign. No payment processing, no card fields.
4. **Security pack and continuity on the landing site**: a page that links brief 111's security docs, states read-only in plain words, and answers "what if Racklore goes away" (data export at any time, documented formats, an escrow option to discuss).
5. **Integrator program**: a landing page and an in-app referral link for system integrators; a referred plant shows its integrator on the plan; the integrator gets a co-branded copy of the line health report.
6. **Messaging everywhere a price shows**: lead with "first line free for 30 days", then the per-line price; say it works alongside the plant's CMMS.

## Done means
Rules tests for every plan and quote case (lines, caps, budget-year start dates); store/API tests incl. RLS; PDFs have stable bytes; web tests for the plan page; e2e: start a pilot with criteria → evidence confirmed → results PDF → quote PDF. Landing pages build. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (112-115) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
