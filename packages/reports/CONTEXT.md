# reports

One job: build printable and exportable report blocks (one-pager, letter of intent, pilot proof, packs).

## Reads
- Approved snapshots and facts passed in by the API or worker (`src/reports/pilot_proof.py`, `one_pager.py`, `loi.py`, `packs.py`).

## Does
Assembles typed blocks from approved data only; anonymises where the brief says so.

## Writes
Report blocks returned to the caller. No database access of its own.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
No dedicated job in `ci.yml`. Installed by the `api`, `worker`, `contracts` and `boundaries` jobs; exercised by API tests and the e2e job. Gap: no `pytest packages/reports` step.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
