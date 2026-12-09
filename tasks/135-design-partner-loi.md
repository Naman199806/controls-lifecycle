# 135 Design-partner LOI: turn a good conversation into a signed, non-binding letter of intent

Why (investor call, Dec 9): investors want LOIs from plant managers. The founder needs a one-click way to prepare a clean LOI after every good call, and to see which are signed.

This brief OWNS: `db/migrations/0061_loi.sql` (founder table `design_partner_loi`: plant, contact name, title, email, line, pilot start, success criteria, price after pilot, status: draft | sent | signed | declined | expired, signed file ref, notes; RLS: platform admins only), `packages/store/src/store/loi.py` + tests, `services/api/src/api/routes/loi.py` + tests (admin only, plus a signed-link page where the plant views and downloads its LOI), the LOI template in `packages/reports/**` (PDF and DOCX), `apps/landing/design-partner.html` + tests (what a design partner gets and gives, and a request form), `apps/web/app/admin/design-partners/**`, `apps/web/features/loi/**`, `tests/e2e/test_loi.py`, `docs/legal/loi-template.md`, `docs/screenshots/135/**`.

## The LOI (one page, plain words, non-binding)
- The plant intends to run a free 30-day pilot on one named line, starting on a date.
- Success criteria picked from a list (time to fix, repeat stops, discontinued parts found, OEE change), each with a target.
- If the criteria are met, the plant intends to consider a paid plan at the published price; no obligation.
- What Racklore provides: read-only setup, the security pack, weekly check-ins, data export and deletion at the end.
- Signature lines for the plant contact and the founder, with dates.
- Footer: "Non-binding letter of intent. Not a contract. Review with your counsel." `docs/legal/loi-template.md` states that the template needs a lawyer's review before first use.

## Founder view
LOIs by status, days since sent, a reminder after 7 days in "sent", and a count for the deck ("3 signed LOIs").
It never sends email by itself: it prepares the email text and the PDF; the founder sends them.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/features/lines/tabs.ts`, `apps/web/app/machines/[id]/page.tsx`, `tests/browser/playwright.config.ts`, and any file another brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Prefix new Pydantic model names with your feature (for example `CockpitOut`) so OpenAPI names never collide. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots (1440 and 390) in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open a draft PR (`gh pr create --draft`). Final report under 200 words.
