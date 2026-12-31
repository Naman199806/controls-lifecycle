---
type: process
status: verified
verified: 2026-12-20 @ 4e71a511
description: A controller or plant export file becomes devices and rows in the database.
consumes: []
produces: [../objects/plant-model/machine.md, ../objects/work/work-order.md]
---

# File ingest

A controller or plant export file becomes devices and rows in the database.

## Input → Movement → Output

Input: an export file (controller files .l5x, .aml and GX Works .csv at `/ingest/file`; work orders, storerooms and tables have their own routes: `routes/work_orders.py`, `storeroom.py`, `table_import.py`). Movement: pick up, validate, parse with the format's parser, then store. Output: devices, assets and rows tied to a tenant.

## Why this shape

Untrusted files are parsed in one place with `defusedxml`; the API rejects the wrong type with a clear code (415, 422) instead of guessing, and heavy parses are jobs so the API stays fast.

## Steps

1. The collector watches export folders and hashes new files (`collector/scanner.py:15`, `:26`); a person can also upload in the web app.
2. The upload goes to the API with an API key (`collector/client.py:15`, `services/api/src/api/core/auth.py` path 2).
3. `POST /ingest/file` picks a handler by extension from the registry (`routes/ingest.py:15`, registry imported at `:10` from `routes/ingest_registry.py`) and maps parser errors to 415, 422 or 501 (the registry holds three extensions, `ingest_registry.py:100`; nothing raises `NotImplementedYet`, so the 501 branch is a ghost).
4. Big files and AI steps are submitted as jobs (`jobqueue.submit`, `jobqueue/client.py:40`); the API returns 202 with a job id.
5. The worker runs the job, classifies failures into retryable and permanent (`worker/jobs.py:32`), calls the `parser` formats (`packages/parser/src/parser/formats/`) and saves through `store`.
6. Status is polled from `jobqueue.pg_status`.

A first day runs every file kind through its screen: `tests/browser/specs/stack/z-from-zero.stack.ts`, with what is still awkward in [first-day](../../docs/pilot/first-day.md). Work orders match a machine by exact asset ID first (`parser.workorders`).

One page takes any file: `/add-data/files` says what it is by fixed rules and hands it to the screen that reads it (`apps/web/features/add-files`). Names that differ from ours are asked about once (`/known-names`, `store/known_names.py`); the MES, work-order, asset-register, PM, table and floor-plan imports read the answers. Nothing is merged without a yes. A machine name that matches nothing with certainty is asked about, with the closest names; until a person answers, the stop's row is counted as waiting, not matched (brief 358).

A manual (PDF) is its own path: `routes/manuals.py` and the `extract_manual_parts` job read the text; pages that are only pictures are read by OCR in `worker/jobs_scans.py` (job `read_manual_scans`), a few pages per run, with progress in `machine_manual`. A scanned page that looks like a table (`parser/documents/scan.py` `looks_like_table`, from the picture) but gives no rows is kept on `machine_manual.unread_tables` with why (coarse, tilted, handwriting, unclear) and said on the manual. Every value waits for a person with its page and a picture of the place (`GET /machines/{id}/manual-values/{extraction_id}/picture`); a person can also type one from a page. Uploaded files lose the hidden data of their pictures first (`parser.core.clean_upload`). With an embedding provider and AI on, the job also writes the manual's passages ([manual-search](../objects/work/manual-search.md)).

Numbers and dates in every file are read by `parser.core.reading`, a column at a time ([rules](../../docs/reading-numbers-and-dates.md)). The work order, MES, process, storeroom and table import routes say how an unclear column was read and take a switch; a choice made at import is kept per file format (`import_reading_choice`, `store/reading_choices.py`). Past imports are compared with their file, read only, at `/imports/recheck` (brief 394).

## If you change this

- **Hits:** parser formats and their tests, the registry's accepted extensions, job kinds, the collector's upload client.
- **Does not hit:** live data (it has its own path), `rules` verdicts (they run on stored devices later).

## Surfaces

| Surface | Role |
|---|---|
| Collector | uploads files |
| Web import pages | upload and poll |
| Worker | runs the heavy parse |

## See

- Objects: [machine](../objects/plant-model/machine.md), [work-order](../objects/work/work-order.md)
- Floor plans: `routes/layout_import.py` previews a DXF (`parser.cad_plan`) and confirms a layout draft; it writes nothing ([floor-plans](../../docs/integrations/floor-plans.md)).
- Source: [packages/parser/CONTEXT.md](../../packages/parser/CONTEXT.md)
