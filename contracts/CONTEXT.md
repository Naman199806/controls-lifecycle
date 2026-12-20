# contracts

One job: the generated OpenAPI document; web types come from it.

## Reads
- `services/api` route and schema definitions.

## Does
`openapi.json` is regenerated; the web client types follow.

## Writes
`openapi.json`. Never hand-edit it.

## May import
Not Python code; no import contract.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `contracts` in `ci.yml` (`scripts/export_openapi.py --check` fails on drift; `npm run check:api` checks the web types). See `docs/contracts.md`.

See also: [map/AGENTS.md](../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md).
