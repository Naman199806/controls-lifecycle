-- 0033 Obsolescence and capex roadmap per line, roll-up to plant (brief 99). Additive only.
--
--  * roadmap: one per line. The migration packages themselves are computed by rules.roadmap from the line's
--    devices, lifecycle records, prices and work orders each time; only what people enter is stored.
--  * roadmap_package: a person's estimate for one package (keyed by the package key rules.roadmap gives):
--    package cost, extra cost (labour, engineering) added to catalog prices, cutover hours, a note.
--  * roadmap_scenario: yearly budget caps, must-do and excluded packages (inputs JSON) and the plan
--    rules.roadmap computed from them (result JSON) with the calculator version. The AI executive summary
--    paragraph is stored beside it (text, model, the facts it cites); it never changes a number.
--    Status draft -> approved | rejected; approved | rejected -> draft.
--  * roadmap_approval: who approved, rejected or withdrew a scenario, when and why. Insert-only from the app.
-- Read-only toward the plant: nothing here writes to a PLC, MES or CMMS, and nothing is purchased.

create table roadmap (
  id           uuid primary key,                               -- UUIDv7 from the app
  tenant_id    uuid not null references tenant(id) on delete cascade,
  line_id      uuid not null references line(id) on delete cascade,
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  constraint roadmap_tenant_id_uniq unique (tenant_id, id),       -- target of tenant-scoped FKs
  constraint roadmap_line_uniq unique (tenant_id, line_id)
);
create index roadmap_line_idx on roadmap (line_id);
create index roadmap_created_by_idx on roadmap (created_by);

alter table roadmap enable row level security;
create policy tenant_isolation on roadmap for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table roadmap_package (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  roadmap_id       uuid not null,
  package_key      text not null check (length(package_key) between 1 and 64),
  cost_low         double precision check (cost_low >= 0),
  cost_high        double precision check (cost_high >= 0),
  extra_low        double precision check (extra_low >= 0),
  extra_high       double precision check (extra_high >= 0),
  downtime_low     double precision check (downtime_low >= 0),
  downtime_high    double precision check (downtime_high >= 0),
  note             text check (length(note) <= 500),
  updated_by       uuid references auth.users(id) on delete set null,
  updated_at       timestamptz not null default now(),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's roadmap
  foreign key (tenant_id, roadmap_id) references roadmap (tenant_id, id) on delete cascade,
  constraint roadmap_package_key_uniq unique (roadmap_id, package_key),
  constraint roadmap_package_cost_pair check ((cost_low is null) = (cost_high is null) and
                                              (cost_low is null or cost_low <= cost_high)),
  constraint roadmap_package_extra_pair check ((extra_low is null) = (extra_high is null) and
                                               (extra_low is null or extra_low <= extra_high)),
  constraint roadmap_package_downtime_pair check ((downtime_low is null) = (downtime_high is null) and
                                                  (downtime_low is null or downtime_low <= downtime_high))
);
create index roadmap_package_roadmap_idx on roadmap_package (tenant_id, roadmap_id, package_key);
create index roadmap_package_updated_by_idx on roadmap_package (updated_by);

alter table roadmap_package enable row level security;
create policy tenant_isolation on roadmap_package for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table roadmap_scenario (
  id                  uuid primary key,
  tenant_id           uuid not null references tenant(id) on delete cascade,
  roadmap_id          uuid not null,
  name                text not null check (length(name) between 1 and 120),
  status              text not null default 'draft' check (status in ('draft', 'approved', 'rejected')),
  inputs              jsonb not null,                            -- rules.roadmap.ScenarioIn
  result              jsonb not null,                            -- rules.roadmap.Plan for those inputs
  calculator_version  text not null check (length(calculator_version) between 1 and 40),
  summary             text check (length(summary) <= 4000),      -- AI executive summary paragraph
  summary_model       text check (length(summary_model) <= 200),
  summary_cites       jsonb not null default '[]'::jsonb,        -- [{id, label, value}] facts the paragraph cites
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint roadmap_scenario_tenant_id_uniq unique (tenant_id, id),
  constraint roadmap_scenario_cites_array check (jsonb_typeof(summary_cites) = 'array'),
  foreign key (tenant_id, roadmap_id) references roadmap (tenant_id, id) on delete cascade
);
create index roadmap_scenario_roadmap_idx on roadmap_scenario (tenant_id, roadmap_id, id);
create index roadmap_scenario_created_by_idx on roadmap_scenario (created_by);

alter table roadmap_scenario enable row level security;
create policy tenant_isolation on roadmap_scenario for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table roadmap_approval (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  scenario_id   uuid not null,
  decision      text not null check (decision in ('approved', 'rejected', 'withdrawn')),
  note          text check (length(note) <= 1000),
  decided_by    uuid references auth.users(id) on delete set null,
  decided_at    timestamptz not null default now(),
  foreign key (tenant_id, scenario_id) references roadmap_scenario (tenant_id, id) on delete cascade
);
create index roadmap_approval_scenario_idx on roadmap_approval (tenant_id, scenario_id, id);
create index roadmap_approval_decided_by_idx on roadmap_approval (decided_by);

alter table roadmap_approval enable row level security;
create policy tenant_isolation on roadmap_approval for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
