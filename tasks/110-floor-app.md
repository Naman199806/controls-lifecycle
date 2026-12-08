# 110 Floor app: scan a machine, see its fixes, log what you did, even offline

Why: maintenance works at the machine, often with poor Wi-Fi and gloves on. They need one tap from a QR label to the machine's faults, spares and SOPs, and a quick way to log work by photo or voice that syncs later.

This brief OWNS: `apps/web/app/floor/**` (new), `apps/web/features/floor/**` (new), `apps/web/public/sw.js` (new service worker, scoped to /floor), `apps/web/public/manifest.webmanifest` (new), `packages/store/src/store/machine_tags.py` (new) + tests, `db/migrations/0043_machine_tags.sql` (tenant table, RLS: machine_tag (token, machine, printed_at, revoked)), `services/api/src/api/routes/floor.py` (new: resolve tag → machine, batched offline sync) + tests, `tests/e2e/test_floor.py`, `tests/browser/specs/floor.spec.ts`, `docs/screenshots/110/**`.

## Work
1. **QR labels**: per line, print a sheet of labels (PDF, 2×5 per page) with machine name and a random token (no ids in the URL). Revoke and reprint.
2. **Scan → machine card**: open faults, last 3 fixes, spares with stock (use PartChip from brief 108 if merged, else a local badge), SOP buttons, "start work".
3. **Log work**: big buttons, photo with caption, voice note (uses the existing voice route), parts used (decrements nothing; it proposes a stock change for review), time on job.
4. **Offline**: the last 50 machines and their cards are cached; logs queue in IndexedDB and sync when back online, with clear "waiting to send" state; conflicts are kept as two entries, never overwritten.
5. **PWA**: installable, works in landscape on a rugged tablet, 48px targets, high contrast.

## Done means
Store/API tests incl. RLS and token revoke; browser tests for scan → card → log → offline queue → sync (Playwright offline mode); web unit tests for the queue; e2e: print labels, resolve a token, sync a batch with one conflict. Screenshots on phone and tablet sizes.
## Shared files: do not edit, write "Integration notes" in the PR instead
`services/api/src/api/main.py`, `services/api/src/api/core/auth.py` (ROUTE_SCOPES), `packages/jobqueue/src/jobqueue/client.py` (KINDS), `packages/store/src/store/__init__.py`,
`docs/error-codes.md`, `data/taxonomy/equipment.yml`, `apps/web/components/shell/**` (nav), `apps/web/app/machines/[id]/page.tsx` (add links there via notes), and any file another brief in this wave (107-111) owns. Exception: brief 111 owns `services/api/src/api/core/auth.py` this wave.
You may regenerate `contracts/openapi.json` + `apps/web/lib/api/schema.d.ts`; Claude redoes it at merge. Migrations: only the number your brief names.

## Done means
Tests first (synthetic fixtures only). Your tests, `pytest packages/parser`, `pytest tests/e2e` pass; if you touched apps/web: `npm run lint && npm test && npm run build && npm run check:api`.
Add an e2e scenario for new capabilities. UI follows `docs/design-system.md` with screenshots in `docs/screenshots/<brief>/` embedded in the PR.
Read-only toward PLCs, robots and MES, always. AI proposes and cites, a person confirms, fixed rules and calculators decide. No LLM or network in tests (FakeLLM). Commit, push, open the PR. Final report under 200 words.
