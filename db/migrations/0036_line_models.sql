-- 0036 Line models and simulation runs (brief 102). Additive only.
--
--  * line_model: one editable simulation model per line (machine order, buffers, cycle times, stop modes,
--    scrap; JSON of rules.line_sim.LineModel). `version` counts the edits (optimistic locking: a save names
--    the version it edited); `model_version` is the content hash the engine reports. The last calibration
--    (replay of the window the model was built from vs the actual OEE) is kept with its status, and is
--    cleared whenever the model changes.
--  * sim_run: one simulation (calibration or what-if) with its inputs (model + changes), outputs, seed,
--    replications, horizon, engine version and model version, so any run can be reproduced. Insert-only
--    from the app. A what-if may name the improvement proposal it tested.
-- Read-only toward the plant: models are built from copies of MES exports; nothing is written to a PLC or MES.

create table line_model (
  id                  uuid primary key,                       -- UUIDv7 from the app
  tenant_id           uuid not null references tenant(id) on delete cascade,
  line_id             uuid not null references line(id) on delete cascade,
  model               jsonb not null,                         -- rules.line_sim.LineModel
  version             integer not null default 1 check (version >= 1),
  model_version       text not null check (length(model_version) between 1 and 40),
  calibration         jsonb,                                  -- rules.line_sim.Calibration for this model
  calibration_status  text check (calibration_status in ('calibrated', 'not_calibrated', 'no_data')),
  updated_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint line_model_tenant_id_uniq unique (tenant_id, id),
  constraint line_model_one_per_line unique (tenant_id, line_id),
  constraint line_model_is_object check (jsonb_typeof(model) = 'object'),
  constraint line_model_calibration_pair check ((calibration is null) = (calibration_status is null))
);
create index line_model_line_idx on line_model (line_id);
create index line_model_updated_by_idx on line_model (updated_by);

alter table line_model enable row level security;
create policy tenant_isolation on line_model for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table sim_run (
  id                  uuid primary key,                       -- UUIDv7 from the app
  tenant_id           uuid not null references tenant(id) on delete cascade,
  line_id             uuid not null references line(id) on delete cascade,
  kind                text not null check (kind in ('calibration', 'what_if')),
  proposal_id         uuid,
  label               text check (length(label) <= 200),
  seed                bigint not null check (seed >= 0),
  replications        integer not null check (replications between 1 and 1000),
  horizon_minutes     double precision not null check (horizon_minutes > 0),
  engine_version      text not null check (length(engine_version) between 1 and 40),
  model_version       text not null check (length(model_version) between 1 and 40),
  line_model_version  integer,                                -- line_model.version simulated (null: unsaved draft)
  inputs              jsonb not null,                         -- {model, changes, settings}
  outputs             jsonb not null,                         -- CompareResult | Calibration
  summary             text check (length(summary) <= 2000),
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  constraint sim_run_inputs_object check (jsonb_typeof(inputs) = 'object'),
  constraint sim_run_outputs_object check (jsonb_typeof(outputs) = 'object'),
  -- FK checks bypass RLS: pairing tenant_id with the proposal stops a run pointing at another tenant's proposal
  constraint sim_run_proposal_fk foreign key (tenant_id, proposal_id)
    references improvement_proposal (tenant_id, id) on delete set null (proposal_id)
);
create index sim_run_line_idx on sim_run (tenant_id, line_id, id);
create index sim_run_line_fk_idx on sim_run (line_id);
create index sim_run_proposal_idx on sim_run (tenant_id, proposal_id);
create index sim_run_created_by_idx on sim_run (created_by);

alter table sim_run enable row level security;
create policy tenant_isolation on sim_run for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
