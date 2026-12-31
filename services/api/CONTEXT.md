# api

One job: the HTTP edge (FastAPI): auth, permissions, one route file per resource, errors and request ids.

## Reads
- Bearer JWT or `X-API-Key` (`src/api/core/auth.py`); settings (`core/settings.py`).
- Packages `parser`, `rules`, `ai`, `jobqueue`, `store`, `cad`, `reports`, `integrations`.
- Source clocks (brief 366): `source_clock.py` applies an accepted correction while numbers are worked out (stored values unchanged); `routes/source_clock.py` serves `GET /clocks` and accept / end / undo under `/connections/{id}/clock-correction` (`connections.edit`).
- Catch-up after an outage (brief 363): `catch_up.py` decides when a backlog is worked into the numbers, the time left and whose turn it is (one API process); `routes/catch_up.py` answers `GET /lines/{id}/catch-up`. A rebuild asks the rules for events and counts only, one machine's values at a time (brief 372).

- Plant PC warnings (brief 367): `plant_pc.py` takes the heartbeat's `pc` block, tracks each problem in `collector_pc` and tells our side once; `routes/plant_pc.py` answers `GET /plant-pc`, and `/collector-fleet` carries the same line.

## Does
Brief 370: `core/collector_keys.py` holds a collector's key to the collector's routes (main.py turns it on).
`core/self_serve.py` (brief 325) finds the company of a token that carries none, from the person's memberships. It and `core/deprovision.py` remember nothing in production (brief 330): removal and role changes count on the next request.
Brief 335: the permission role comes from the job (`store.permissions.role_for_job`), never from the view (`PUT /me/profile`); no job is floor work only; SCIM `roles` sets the job. `routes/tenants.py` (briefs 40, 330): members with names (emails for owner/admin only), job changes, invites with a job and line, list and cancel.

Maps HTTP to package calls in `src/api/routes/` (about 140 files; a module that defines `router` registers itself through `src/api/registry.py`, so `main.py` is not edited to add a route; a module with no router fails startup by name), checks permissions (`core/permissions.py`; who may change what, per write route, in `core/write_rules.py`, brief 328: a new write route goes in that table or the build fails), maps error codes to status in one place (`core/errors.py`), enqueues heavy work as jobs (202 + job id). Line layouts (`routes/layout.py`, brief 307): current, draft, publish, versions, restore; update your own draft and keep/serve the drawing behind it as sanitised SVG (317). A draft save that names the revision it saw gets 409 `STORE_DRAFT_CHANGED` if it moved on (324).
`routes/floor_settings.py` (brief 319) is `GET/PUT /me/floor-settings`: your own language, glove and glare.
`routes/plant_map.py` (brief 316) is the plant floor plan: read with `plant:read`, limited to the plants a person may see (admins and operations: all; others: their teams'; a one-plant company: everyone); upload with `ingest:write`.

Company export and two-person deletion (`routes/tenant_admin.py`) and photo and audit retention (`routes/data_lifecycle.py`) are brief 303; the work itself runs in the worker.

`routes/line_sim.py` (briefs 102, 347) is the line model and its what-ifs; `try-change` answers one plain choice about one machine or says what is missing, `try-change/keep` makes it an improvement project, and `/projects/{id}/estimate` reads that estimate beside the project's result check.
`routes/machine_sizes.py` (brief 352) gives each machine its starting size and source and reads data sheets for sizes.
`routes/draft_layout.py` (brief 343) drafts a layout from the machine order, records confirm and replaced, and keeps a photo to trace (PNG/JPEG only, hidden data removed).
`routes/machine_models.py` (brief 314) takes a STEP / IGES upload for a machine, queues the conversion, serves the GLB levels and records which way the model faces (brief 318) and how it is tipped to stand up (324). The same router reads a line's shapes and saves the one chosen for a machine (brief 338).

`routes/ai_switch.py` (brief 321) is `GET/PUT /settings/ai`. `core/ai_switch.py` tells the guard around every model client how to read it, so an off company gets 403 `AI_OFF` or the rules-only answer.

`routes/machine_summary.py` (brief 309) is the one-call machine card: it decides the caller's card role from the access matrix, never queries a section that role does not get, and caches the answer 5 s per machine.

`routes/signal_groups.py` (brief 365) approves a line's signals in groups and undoes them; the server works the groups out again on every approval, and the collector's map also lists waiting tags while someone looks.

`routes/machine_help.py` (brief 344) is fix-it-from-the-map: `/machines/{id}/help`, `on-it`, `fix`, `ask` and `/lines/{id}/on-it`. It joins tickets, fault fixes, stop reasons, routing, SOPs, manuals and spare stock. The `on-it` routes are left out of the audit log on purpose: who is helping is never listed per person.

`routes/carry.py` (brief 359): `/repairs/*` (lasting or temporary, closing), `/lines|machines/{id}/repairs`, `/lines/{id}/carried-over`, `/handover-carry/{kind}/{id}`. Both handover sign routes call its `on_signed`.

`routes/machine_tests.py` (brief 374) is "Test on one machine": start, tap, stop and read one run; verdicts from `rules.machine_test` are worked out on each read, and it says simulator, real or not confirmed from the connection itself.
`source_identity.py` (brief 377) keeps the identity a collector heartbeat carries and serves `GET /connections/{id}/identity`; the identity is never logged.

`routes/pilot_command.py` (brief 306) is Racklore staff's one page per pilot (admin scope): the risk, go / no-go and weekly-note rules live in that file; it reads across tenants through `store.pilot_command` and sends nothing.

## Writes
`access_reads.py` (brief 386) is the `refused` list of `GET /access/me`: add a read there when only some people may ask it; `tests/e2e/test_page_reads.py` holds it to the routes' answers. Access decisions per route module in `tests/inventory/<module>.json` (read access and write permission, one small file each). A route on a company's own keys or connections depends on `require_company_admin()` (brief 392), not on the `admin` scope.
JSON responses, rows through `store`, jobs through `jobqueue`. The OpenAPI document is generated into `contracts/openapi.json`.

## May import
Layer `api | worker | collector` (independent): may import `ai`, `rules`, `jobqueue`, `store`, `cad`, `integrations`, `reports`, `parser`. Never the worker or collector.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `api` in `.github/workflows/ci.yml` (`pytest -q`). Coverage floor 92. Contract drift: job `contracts`.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

Every upload is read by `deps.read_upload` (or cleans itself: ticket files, papercut screenshots), so pictures are stored without hidden data (brief 323).

A collector's key names its lines (brief 371): `key_lines.py` holds each collector route to them, `core/people.py` checks that a named person is the company's own. `GET /settings/data-retention/removed` (brief 376) says which connections have had raw values removed; `_rebuild` in `routes/connections.py` never reaches behind that line.
