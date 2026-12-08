# 119 Trust from proof: design-partner program, reference stories, and who we are

Why (buyer panel rerun, Dec 8 2026, same 20 simulated plant buyers): price is no longer the blocker (nobody rejects $6K for the first line) and 18 of 20 would consider the free pilot, but trust is still the top reason to say no (9), habit doubled (6: "a second system next to my CMMS", "techs won't open another app at 2 a.m."), the IT/OT review would eat the 30-day pilot, messy data sounds like months of setup, and the $12K plant cap now reads as too expensive next to $6K per line. Trust is the top reason to say no, and buyers ask for a plant like theirs that already runs it. This brief turns each pilot into proof the next plant can check.

This brief OWNS: `packages/store/src/store/references.py` (new) + tests, `db/migrations/0051_references.sql` (tenant tables, RLS: reference_story (plan, status: draft | plant_review | approved | withdrawn, anonymised, quote, metrics JSON, approved_by name), reference_call (who can be called, contact consent, availability)), `services/api/src/api/routes/references.py` (new) + tests, `packages/ai/src/ai/features/case_study/**` (new; drafts from confirmed pilot results only; FakeLLM in tests), `apps/web/app/settings/references/**` (new), `apps/web/features/references/**` (new), `apps/landing/customers.html` and `apps/landing/about.html` (new), `docs/commercial/design-partners.md` (new), `tests/e2e/test_references.py`, `docs/screenshots/119/**`.

## Work
1. **Design-partner program**: terms in `docs/commercial/design-partners.md` (free pilot plus a discounted first year in exchange for feedback, a reference call and an anonymised story), visible on the plan page.
2. **Reference story from real results**: when a pilot ends, draft a one-page story only from confirmed pilot results (brief 107) and plan criteria (brief 115): the problem, what Racklore found, numbers with their evidence. The AI only words it; every number comes from confirmed results. The plant reviews, edits, chooses named or anonymised, and approves with a name. Nothing is published without approval; withdrawal removes it everywhere.
3. **Landing pages**: "Customers" lists approved stories (anonymised as "Tier 1 automotive supplier, Ohio"); "About" says who we are, the founder's plant background, where data lives, and what happens to customer data if Racklore ends (export at any time, documented formats, escrow on request).
4. **Reference calls**: a plant can agree to take a call; prospects can request one from the landing page; requests reach the founder, never the plant directly.

## Done means
Store/API tests incl. RLS and the approval rule (nothing public before approval); AI tests with FakeLLM (no number without a confirmed result behind it); web tests; landing pages build; e2e: pilot results → draft story → plant edits and approves anonymised → appears on the customers page → withdrawn → gone. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (116-120) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
