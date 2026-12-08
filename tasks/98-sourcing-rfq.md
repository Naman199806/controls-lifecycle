# 98 Parts sourcing: request quotes from distributors, refurbishers and surplus (human approved)

Why: once we know a part is end-of-life and not on the shelf, the next step is buying it. Making that one click turns Racklore into the place purchasing works, and later into transaction revenue.

Line-first rule (founder decision, Dec 8): every module works for ONE line by default (line picker, line-scoped data, line URLs under /lines/{id}/...). The plant view is only a roll-up of lines. Reuse brief 90 shared pieces: LineTabs, MachineTabs, PartAvailability, deep links; add your tab/links through Integration notes.

Own: `packages/rules/src/rules/sourcing.py` (new: compare quotes: price, lead time, condition new/refurb/surplus, warranty, counterfeit-risk rules for grey market) + tests, `packages/store/src/store/sourcing.py` (new) + tests, `db/migrations/0032_sourcing.sql` (tenant tables, RLS: supplier (tenant's own list + condition types), rfq, rfq_line, quote, decision), `services/api/src/api/routes/sourcing.py` (new) + tests, `packages/ai/src/ai/features/rfq_parse/**` (new: read a pasted/forwarded quote into fields, cited) + tests, `apps/web/app/sourcing/**`, `apps/web/features/sourcing/**` (new), `tests/e2e/test_sourcing.py`, `docs/screenshots/98/**`.

- **RFQ from anywhere a part shows** (brief 90 component action "Get quotes"): part, quantity, need-by, condition allowed; picks suppliers from the tenant's list.
- **Sending**: generates the RFQ email/text per supplier for the buyer to send from their own mail (mailto + copy); no automatic emails and no purchasing in this brief. Records sent date.
- **Quotes in**: buyer pastes or uploads the reply; AI extracts price, lead time, condition, warranty with quotes from the text; buyer confirms. Comparison table with fixed rules (cheapest acceptable, fastest, risk flags such as no warranty or unknown source for safety parts).
- **Decision** recorded (who, why); links to the work order/proposal; lifecycle and spares views show "on order".
- No payments, no orders placed by us. Clearly marked.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-20/21 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
