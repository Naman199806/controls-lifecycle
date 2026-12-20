# cad

One job: deterministic CAD part parameters, design-for-manufacture checks and export.

## Reads
- Part parameters and templates (`src/cad/templates/`, `core/`).

## Does
Checks DFM rules (`dfm.py`) and writes export files (`export.py`).

## Writes
Export bytes returned to the caller; no database, no plant system.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `cad` in `.github/workflows/ci.yml` (`pytest -q`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
