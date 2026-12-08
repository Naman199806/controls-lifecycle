# 80 Public part lookup (free, no login)

Why: traction. A free page where anyone types a catalog number and sees lifecycle status, cited source and replacements brings search traffic and leads.

Own: `services/api/src/api/routes/public_lookup.py` (new) + tests, `packages/store/src/store/public_lookup.py` (new, read-only queries on the shared catalog, never tenant tables) + tests,
`apps/landing/lookup/**` (new static page + small JS, or `apps/web/app/(public)/parts/**` if simpler; pick one and justify), `tests/e2e/test_public_lookup.py`, `docs/runbooks/public-lookup.md` (new), `docs/screenshots/80/**`.

- **API**: unauthenticated GET by catalog number (normalized with `normalize_catalog_number`), returns only shared-catalog facts that a person has confirmed: status, dates, source URL + quote, rule-verdict replacements. No tenant data, no AI calls, no unconfirmed proposals. Not in ROUTE_SCOPES as authenticated; list the public route under Integration notes.
- **Abuse limits**: per-IP rate limit (in-memory token bucket, configurable), max length and character set on the input, cache headers, no enumeration endpoint.
- **Page**: search box, result card (status pill, last checked, cited source, replacements with verdict), "not in our catalog yet: get notified" capturing email through the existing Netlify waitlist form, link to sign up. SEO basics (title/description per query page is optional).
- Logs: count lookups and misses (no IPs stored beyond the rate limiter window); misses feed the catalog bootstrap list.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-16 or wave-17 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
