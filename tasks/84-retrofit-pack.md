# 84 Retrofit pack: spare PLC I/O, wiring sketch and bill of materials

Why: "add a sensor" needs three answers: which PLC input is free, how it is wired, and what to buy. We already have the PLC program, the part catalog, spares and lifecycle data, so we can draft all three.

Own: `packages/rules/src/rules/spare_io.py` (new, deterministic) + tests, `packages/rules/src/rules/wiring.py` (new: wiring sketch as data + SVG renderer) + tests, `services/api/src/api/routes/retrofit.py` (new) + tests,
`apps/web/features/retrofit/**` (new), `apps/web/app/machines/[id]/retrofit/**` (new), `tests/e2e/test_retrofit.py`, `docs/screenshots/84/**`. No migration: a retrofit pack is generated on request and can be attached to a proposal's inputs JSON (Integration notes).

- **Spare I/O finder** (`rules.spare_io`): from the imported L5X/AML/GX Works data (modules with catalog numbers, channel counts from a small data file, used tags/aliases), list free channels per card with type (DI/DO/AI/AO), voltage, sinking/sourcing. Uncertain cases (no alias data) are marked "verify on site", never guessed as free.
- **Wiring sketch** (`rules.wiring`): sensor (from brief 79 selection or typed) to terminal to card channel, with wire colours per the sensor's standard pinout (M12 A-coded), power, fusing note, PNP/NPN compatibility check against the card (deterministic, cited). Rendered as a clean SVG and printable PDF page. Header: "Draft for a qualified electrician. Verify against the machine's electrical drawings."
- **Bill of materials**: sensor, cable, connector, bracket (link to brief 83 when present), terminal, with what is already on the shelf (spares) and lifecycle status.
- **PLC change note**: a text snippet of the tag/alias to add, as documentation only. Never generates a download or writes to a controller.
- **Web**: Retrofit page on the machine: choose card/channel (suggested first free one), sensor, see sketch + BOM, export PDF.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another wave-18 brief owns.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
