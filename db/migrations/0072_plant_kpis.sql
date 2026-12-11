-- 0072 Plant-reported KPIs (brief 161): what the plant's own system said per period, kept beside our counts so the
-- KPI check page can show the plant's number next to Racklore's. Additive only.
--
--  * production_run.plant_availability / plant_performance / plant_quality / plant_oee: 0 to 1 (performance may
--    pass 1; 2 = 200% is the ceiling). Null when the export did not carry it. Never used to compute our KPIs.
--  * production_run.ideal_cycle_basis: 'rated' (a nameplate or standard speed) or 'derived' (worked out from the
--    plant's own numbers, e.g. plant run time / plant ideal quantity). Says whether performance is an independent
--    check. Null when the import did not say.
--  * mes_import.warnings: rows imported with something a person should know ([{row, message}], capped by the app),
--    e.g. a stop whose end time and duration column disagree by more than a minute.
-- RLS: both tables already have tenant isolation (0019). Read-only toward the plant.

alter table production_run add column plant_availability double precision
  check (plant_availability >= 0 and plant_availability <= 2);
alter table production_run add column plant_performance double precision
  check (plant_performance >= 0 and plant_performance <= 2);
alter table production_run add column plant_quality double precision
  check (plant_quality >= 0 and plant_quality <= 2);
alter table production_run add column plant_oee double precision
  check (plant_oee >= 0 and plant_oee <= 2);
alter table production_run add column ideal_cycle_basis text
  check (ideal_cycle_basis in ('rated', 'derived'));

alter table mes_import add column warnings jsonb not null default '[]'::jsonb;
