# 116 Pilot clock starts after IT sign-off; security pack before the first call; plant pricing after the pilot

Why (buyer panel rerun, Dec 8 2026, same 20 simulated plant buyers): price is no longer the blocker (nobody rejects $6K for the first line) and 18 of 20 would consider the free pilot, but trust is still the top reason to say no (9), habit doubled (6: "a second system next to my CMMS", "techs won't open another app at 2 a.m."), the IT/OT review would eat the 30-day pilot, messy data sounds like months of setup, and the $12K plant cap now reads as too expensive next to $6K per line. This brief fixes the IT/OT objection and the plant-cap reaction.

This brief OWNS: `packages/rules/src/rules/pricing.py` and its config (brief 115's), `packages/store/src/store/plans.py` (extend), `packages/store/src/store/it_review.py` (new) + tests, `db/migrations/0048_it_review.sql` (tenant tables, RLS: it_review (plan, status: not_started | pack_sent | questions | approved | declined, reviewer name and email, approved_on, notes), it_review_question (question, answer, answered_by, links to docs)), `services/api/src/api/routes/it_review.py` (new) + tests, `apps/web/app/settings/plan/**` and `apps/web/features/plans/**` (extend), `apps/web/app/it-review/**` (new, public by signed link), `apps/landing/pricing.html` and `apps/landing/security.html`, `docs/commercial/**`, `tests/e2e/test_it_review.py`, `docs/screenshots/116/**`.

## Work
1. **Pilot states**: proposed → IT review → active (30 days) → results → decision. The 30-day clock and day-25 report start only when IT review is approved (or the plant says no review is needed). The plan page shows the state and the days left.
2. **Security pack link for IT, before the first call**: one signed, expiring link (`/it-review/<token>`, no login) showing the pack from brief 111 (data flow, read-only proof, what is stored where, air-gapped and on-prem collector options, sub-processors, export and deletion), a checklist, and a form where the IT reviewer asks questions and marks "approved" with their name. Every question and answer is kept and visible to the plant admin.
3. **Read-only proof the reviewer can see**: the list of permissions Racklore asks for per source (file upload, OPC UA read, SQL SELECT allow-list, historian read token), each with "what we never do".
4. **Plant pricing after the pilot**: remove the public plant cap from the landing pricing page and from the in-app price list before a pilot ends; show "first line $6,000 a year, each extra line $3,000" and "plant pricing after your pilot". The quote generated from pilot results can still offer a plant plan (config value, default cap $12,000), shown next to what the plant would pay per line.

## Done means
Store/API tests incl. RLS and token expiry; rules tests for the clock (no clock until approved, day 25 report date, budget-year start); web tests; e2e: send the pack link → reviewer asks a question → answered → approved → clock starts → day-25 report. Screenshots.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (116-120) owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
