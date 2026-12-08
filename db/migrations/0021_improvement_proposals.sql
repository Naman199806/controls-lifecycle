-- 0021 Improvement and automation proposals with cost and payback (brief 78). Additive only.
--
--  * improvement_proposal: one option to attack one loss of a line (and its machine when the loss has one):
--    horizon short | long, category (fix, spare, PM change, poka-yoke / retrofit, automation, redesign),
--    what / why / risks, cited sources (loss data, work orders, parts, drift flags, manual pages), the
--    payback inputs a person can edit (JSON), the result computed from them by rules.payback (JSON) and
--    the calculator version that computed it. Status draft -> accepted | rejected -> done. The AI writes
--    the text; the money is never the model's: rules.payback computes it from the inputs.
--  * improvement_proposal_status: status history (who, when, from, to, why). Insert-only from the app.
-- An accepted proposal may become a work order in this app's own work_order table (source_format
-- 'proposal'); nothing is written to the plant's CMMS, PLCs or MES.

create table improvement_proposal (
  id                  uuid primary key,                      -- UUIDv7 from the app
  tenant_id           uuid not null references tenant(id) on delete cascade,
  line_id             uuid not null references line(id) on delete cascade,
  machine_id          uuid references machine(id) on delete set null,
  loss_key            text not null check (length(loss_key) between 1 and 300),
  loss_label          text not null check (length(loss_label) between 1 and 300),
  loss_minutes        double precision not null check (loss_minutes >= 0),
  loss_events         integer not null default 0 check (loss_events >= 0),
  loss_window_days    double precision not null check (loss_window_days > 0),
  horizon             text not null check (horizon in ('short', 'long')),
  category            text not null check (category in
                        ('fix', 'spare', 'pm_change', 'poka_yoke', 'retrofit', 'automation', 'redesign')),
  title               text not null check (length(title) between 1 and 200),
  what                text not null check (length(what) between 1 and 2000),
  why                 text not null default '' check (length(why) <= 2000),
  risks               jsonb not null default '[]'::jsonb,       -- [str]
  sources             jsonb not null default '[]'::jsonb,       -- [{id, kind, label, detail, href}]
  status              text not null default 'draft' check (status in ('draft', 'accepted', 'rejected', 'done')),
  origin              text not null default 'ai' check (origin in ('ai', 'manual')),
  model               text check (length(model) <= 200),
  inputs              jsonb not null,                           -- rules.payback.PaybackInputs
  result              jsonb not null,                           -- rules.payback.PaybackResult for those inputs
  calculator_version  text not null check (length(calculator_version) between 1 and 40),
  net_3yr_low         double precision,                         -- copied from result for cheap ranking
  payback_months_low  double precision,
  work_order_id       uuid references work_order(id) on delete set null,
  created_by          uuid references auth.users(id) on delete set null,
  created_at          timestamptz not null default now(),
  updated_at          timestamptz not null default now(),
  constraint improvement_proposal_tenant_id_uniq unique (tenant_id, id),   -- target of tenant-scoped FKs
  constraint improvement_proposal_risks_array check (jsonb_typeof(risks) = 'array'),
  constraint improvement_proposal_sources_array check (jsonb_typeof(sources) = 'array'),
  constraint improvement_proposal_horizon_matches check (
    (horizon = 'short' and category in ('fix', 'spare', 'pm_change', 'poka_yoke')) or
    (horizon = 'long' and category in ('retrofit', 'automation', 'redesign')))
);
create index improvement_proposal_line_idx on improvement_proposal (tenant_id, line_id, id);
create index improvement_proposal_line_fk_idx on improvement_proposal (line_id);
create index improvement_proposal_machine_idx on improvement_proposal (machine_id);
create index improvement_proposal_work_order_idx on improvement_proposal (work_order_id);
create index improvement_proposal_created_by_idx on improvement_proposal (created_by);
create index improvement_proposal_open_idx on improvement_proposal (tenant_id, net_3yr_low desc)
  where status in ('draft', 'accepted');

alter table improvement_proposal enable row level security;
create policy tenant_isolation on improvement_proposal for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table improvement_proposal_status (
  id            uuid primary key,                            -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  proposal_id   uuid not null,
  from_status   text check (from_status in ('draft', 'accepted', 'rejected', 'done')),
  to_status     text not null check (to_status in ('draft', 'accepted', 'rejected', 'done')),
  reason        text check (length(reason) <= 1000),
  changed_by    uuid references auth.users(id) on delete set null,
  changed_at    timestamptz not null default now(),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's proposal
  foreign key (tenant_id, proposal_id) references improvement_proposal (tenant_id, id) on delete cascade
);
create index improvement_proposal_status_proposal_idx on improvement_proposal_status (tenant_id, proposal_id, id);
create index improvement_proposal_status_changed_by_idx on improvement_proposal_status (changed_by);

alter table improvement_proposal_status enable row level security;
create policy tenant_isolation on improvement_proposal_status for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
