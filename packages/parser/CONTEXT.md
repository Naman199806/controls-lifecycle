# parser

One job: turn plant files into `parser.core.Device` objects and normalised catalog numbers.

## Reads
- Controller and plant exports handed in by callers: L5X, AML, GX Works, robot, HMI, CMMS, MES, work-order and storeroom files, and DXF floor plans with `ezdxf` (`src/parser/cad_plan`, extra `cad`; `src/parser/{formats,hmi,cmms,mes,workorders,inventory,robots,tables,...}`).
- Untrusted XML, read with `defusedxml` only.

## Does
Parses, normalises (`normalize_catalog_number`), matches spares, suggests tag maps and migrations. No network, no database, no LLM.

## Writes
Returns plain typed objects (`parser.core.Device`, rows, mappings). Never writes a file, a database row or a plant system.

## May import
Nothing from this repo. It is the bottom layer. `parser.core` imports nothing else from `parser` (contract `parser-core-is-base`).
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `parser` in `.github/workflows/ci.yml` (`pytest -q`).

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

`parser.core.clean_image` (`core/images.py`) is the one place uploaded pictures lose their hidden data (brief 323); Pillow is the `images` extra, used by api and worker.

`parser.core.clean_upload` also strips the hidden records of JPEG and PNG pictures inside PDF and Office files, without re-encoding them (`core/documents.py`, brief 332). `parser.documents.scan` finds pages that are only pictures and reads them with Tesseract (a system program; the `scan` extra is pypdfium2, which draws the page). OCR never corrects a value: low confidence stays visible.

`parser.core.reading` is the one place a plant file's text becomes a number or a date (brief 394): a whole column says how its cells are meant, an unclear column is reported with both readings, and a value that fits neither is a rejected row. Every reader uses it; `apps/web/features/try/stop-log.ts` holds the same rules, checked against `tests/fixtures/reading_examples.json`. See [reading numbers and dates](../../docs/reading-numbers-and-dates.md).
