# store

One job: the only code that reads or writes Postgres; every tenant read goes through row-level security.

## Reads
- `db/migrations/*.sql` define the tables; `src/store/<noun>.py` is one repository per noun (`tickets.py`, `live.py`, `connections.py`, `collector_fleet.py`, ...).
- `src/store/machine_summary.py` (brief 309): the bounded reads behind one machine's card (record, live, alarms, devices, work, spares, documents, parameters). Writes nothing.
- `src/store/project_estimates.py` (brief 347): the estimate an improvement project was kept with (`project_estimate`). Insert-only.
- `src/store/machine_help.py` (brief 344): the "I'm on it" row (one per machine, deleted on release, no history) and the reads its card joins. Changes no stock count.
- `src/store/portfolio.py` (brief 301): per line, open critical tickets (`ticket`), newest data (`production_run`, `downtime_event`, `live_source`) and the KPI definition stamp (`kpi_value.parts`); plus the pure like-for-like comparison. No person is read.
- `src/store/tenant_export.py` / `tenant_delete.py` (brief 303): every table with a tenant column is found from the schema, so a new table is exported and deleted without a list to keep. `tenant_delete.execute` also removes files and writes the signed certificate.
- `src/store/pilot_command.py` (brief 306): Racklore staff's cross-tenant reads for one pilot (service session, the tenant named in every query). Activity is aggregated by role and team in SQL; no person is returned. Writes nothing.
- `src/store/line_areas.py` (brief 346): the reads behind the area filter, per-machine totals for the area numbers, and each person's "my area" (`line_my_area`, own rows only).
- `src/store/layout.py` (brief 307): versions of a line's drawing (`line_layout`, `layout_item`, `layout_link`); save, publish, restore; a save over a draft that moved on raises `StoreDraftChanged` (324); the approved areas of a line (`line_area`, 340); a link's belt (`layout_link.belt`, 351); a version's name and note, and a draft sent to someone who may publish (`line_layout_review`, 353).
- `src/store/floor_settings.py` (brief 319): a person's language, glove mode and glare mode (`user_locale`), own row only.
- `src/store/plant_map.py` (brief 316): the plant's floor plan and where each line sits on it (`plant_plan`, `plant_line_place`); reads the published line layouts for the plant map.
- `src/store/known_names.py` (brief 329): what files call a line or machine (`known_name`, a person's yes or no). `check` says exact, known, ask or none; `aliases` is what imports read. Nothing is matched by similarity alone. A name matching no machine is asked with the closest names and may be answered "none of them" (brief 358).
- `src/store/downtime.py` (brief 357): the one read behind every downtime number, a line's stop log and failure work orders for a window and how far each record reaches. `rules.downtime` chooses between them. Writes nothing.
- `src/store/not_read.py` (brief 358): what of a window was not read on a line; the one read behind the KPI page, handovers, weekly review and cockpit.
- `src/store/kpi_check.py` (brief 369): the two sides of a shift read apart (live connection rows, imported rows), and what a person typed, agreed or noted. Append-only; the newest counts.
- `src/store/machine_tests.py` (brief 374): a "Test on one machine" run, its appended taps, and the arrival times and reading stretches its verdicts need.
- `src/store/source_identity.py` (brief 377): one row per connection of what its source says it is, with the previous words and when they changed. Migration `0377`.
- `src/store/one_source.py` (brief 373): which source counted in a period, and the choices of the export (`line_source_choice`, undone rows kept). Numbers are read from the views `production_counted` and `downtime_counted`, not from the two tables. Migration `0373_one_source.sql`.
- `src/store/repairs.py`, `src/store/carry.py` (brief 359): the lasting-or-temporary answer, and what a handover carries (open items, safety, picks, the frozen copy). Migration `0363_repair_carry.sql`.
- `src/store/manual_words.py` (brief 356): each manual's lines and words (`manual_words`), under RLS; `backlog` lists the manuals still to do, ids only, for the worker.
- `src/store/manual_passages.py` (brief 355): a few lines of a manual page and their embedding (`manual_passage`); the nearest ones for the given documents, under RLS.
- `src/store/machine_sizes.py` (brief 352): what is known of each machine's size (3D model, `machine_datasheet`, the same model drawn elsewhere).
- `src/store/draft_layout.py` (brief 343): whether a line's drawing is still a not-to-scale draft (`line_draft_layout`).
- `src/store/motion.py` (brief 341): a line's mapped good counters and the last stored value of each minute.
- `src/store/machine_shapes.py` (brief 338): the 3D shape chosen for a machine, with who and when; reads one line.
- `src/store/line_3d.py` (brief 342): saved views of a line (a person's own, or named for the line) and where a person placed a spare part on a machine, with who and when.
- `src/store/machine_models.py` (brief 314): one 3D model row per machine (latest upload, last good levels).
- `src/store/tenants.py` (briefs 40, 330): members, invites and jobs. Names and emails come from `member_contacts()` (0330), because `service_role` cannot read `auth.users`; what a caller may see is decided here.
- `src/store/ai_switch.py` (brief 321): the company "AI off" setting (`tenant_ai_setting`); a change writes an audit row.
- `src/store/timeseries/` (briefs 293, 322): tag readings by day, minute and hour roll-ups, backfill, and retention. `retention.apply_retention(engine)` drops expired day partitions, then deletes every other expired raw row (default partition included) tag by tag in batches, each its own transaction, after building the roll-ups; `retention_health` is what `/admin/health` shows. Imported history files are not removed.
- Callers pass a `TenantSession` from `tenant_session(engine, tenant_id, user_id)` (`src/store/session.py:47`).
- `src/store/source_clock.py` (brief 366): the accepted clock correction per connection (audited; one active; undo keeps the row) and what is known about a line's or machine's clocks. `connections.move_stops` and `replace_derived` move stops without recreating them. Migration `0366`. `changeovers.py` also keeps the changeovers found in live values (brief 380, migration `0380`); rows behind the removal line are never replaced.
- `src/store/catch_up.py` (brief 363): one row per outage being caught up (`connection_catch_up`); machines whose state is not known until their value arrives.
- `src/store/connections.py` also holds group approvals of signals (brief 365): `approve_signals`, `remove_approved`, the read window for waiting tags and their latest values.
- `src/store/collector_pc.py` (brief 367): one row per plant site with its collector PC's facts and open problems (`collector_pc`).

## Does
Runs SQL with the caller's tenant set so RLS applies; shapes rows into typed records; raises `Store*` errors from `errors.py`.

## Writes
Rows in Postgres (tenant tables) and nothing else. The worker uses `service_session` for cross-tenant jobs.

## May import
Layer `rules | jobqueue | store | cad | integrations | reports` (independent siblings): may import `parser` only. Never `api`, `worker`, `collector`, `fastapi`, `starlette`, and never a sibling. Also `store` is forbidden to `ai` (contract `ai-no-database`) and to `collector`.
(From `.importlinter`; `lint-imports` in the CI job `boundaries` enforces it.)

## Checked by
CI job `store` in `.github/workflows/ci.yml` (`pytest -q`). Coverage floor 94; RLS tests use Postgres via testcontainers.

See also: [map/AGENTS.md](../../map/AGENTS.md) (what a change here hits), [docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).

`manual_scans.py` is table `machine_manual` (brief 332): pages with and without text per uploaded manual and the cursor of the OCR job.

Brief 381: live values are narrow rows (`connection_value`, `connection_series`, migration `0381`); `connections.py` writes them, reads them together with the old `connection_signal`, and `live_values_move.py` moves the old ones in small steps. `image_cleanup.py` keeps size and hash rows true when the picture clean-up rewrites a file (brief 323). Brief 376: `connections.py` also removes old raw values (`removal_targets`, `removable`, `remove_batch`, `mark_removed`), and `timeseries/retention.py` `apply_live_retention` runs it in small transactions; `retention_health` reports `live_oldest`.

Brief 383: `src/store/parts_not_read.py` reads the parts a counter moved across a stretch that was not read (table `parts_not_read`, migration `0383`, written by `connections.replace_derived`). Time the plant's export fills is left out.
