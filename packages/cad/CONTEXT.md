# cad

One job: deterministic CAD part parameters, design-for-manufacture checks and export; and turning a machine's STEP / IGES model into light GLB (brief 314).

## Reads
- Part parameters and templates (`src/cad/templates/`, `core/`).
- An uploaded STEP / IGES file (untrusted, read only): `model_convert.py` checks it, `model_child.py` opens it in a child process with time and memory limits, `mesh.py` decimates and writes three levels (together under 5 MB).

## Does
Checks DFM rules (`dfm.py`) and writes export files (`export.py`).

## Writes
Export and GLB bytes returned to the caller; no database, no plant system.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `cad` in `.github/workflows/ci.yml` (`pytest -q`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
