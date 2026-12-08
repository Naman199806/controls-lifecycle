# 67 Catalog bootstrap for every equipment vendor

Why: lifecycle facts must exist for common equipment beyond Rockwell/Siemens/Mitsubishi before a pilot, or new customers see "Unknown".

Own: `scripts/catalog_bootstrap/**`, `data/catalog_seeds/**`, `packages/ai/src/ai/features/lifecycle_research.py` + tests, `docs/runbooks/catalog-bootstrap.md`.

- **Seeds** (public model numbers only; CSV vendor, model_or_catalog_number, category from `data/taxonomy/equipment.yml`, family): Atlas Copco and Kaeser (compressors), Ingersoll Rand, FANUC, ABB Robotics, Yaskawa, KUKA (robots),
  Keyence, SICK, Cognex (sensors and vision), Festo and SMC (pneumatics), SEW-Eurodrive, Danfoss, Yaskawa, Allen-Bradley PowerFlex (drives), Mitutoyo, Fluke, Zeiss (measurement), Atlas Copco and Desoutter (fastening tools), Haas and Mazak (CNC), Parker (hydraulics). Roughly 300 entries; vendor names in full.
- **Sources allowlist** in `sources.json` for each vendor's official domain only; respect robots.txt, polite rate limit, cache pages.
- **Research prompt** generalised from PLC modules to equipment: product discontinuation, end of sale, end of service/support, last time buy, successor model. Same rule: every fact becomes a review proposal with quote + source; nothing confirmed automatically.
- Eval set extended with synthetic equipment pages (fake fetcher); report precision/recall per category. CLI unchanged (dry run default, --limit, --max-spend-usd, --yes-spend, --resume).
- Runbook: how to run a capped first batch (target under $5) on the OpenAI key, and how to review results in bulk.

## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py` (only brief 63 may edit it), `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS),
`packages/store/src/store/__init__.py`, `docs/error-codes.md`, `apps/web/components/**` (nav), `data/taxonomy/equipment.yml` and `db/migrations/0015_all_equipment.sql` (already merged: use them, do not change them).
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge.

## Done means
Tests first (synthetic fixtures only, no real customer data). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward plant systems. AI proposes, a person confirms in the review queue, fixed rules decide. No LLM or network in tests (FakeLLM, fake fetchers). Commit, push, open the PR. Final report under 200 words.
