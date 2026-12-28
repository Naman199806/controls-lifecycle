-- 0369 Our live number next to theirs (brief 369). Additive only.
--
--  * kpi_check_typed: the plant's numbers for one shift, typed in by a named person. Never overwritten: a correction is
--    a new row and the newest one counts.
--  * kpi_check_terms: the limits agreed with the plant before the pilot (kept with the pilot) and how the plant says it
--    counts. Never overwritten, so limits changed later can be shown with the old ones.
--  * kpi_check_note: a person's note on why a difference is right or wrong. A note changes no number.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS. Tenant tables with RLS.

create table kpi_check_typed (
  id           uuid primary key,                                   -- UUIDv7 from the app
  tenant_id    uuid not null references tenant(id) on delete cascade,
  line_id      uuid not null references line(id) on delete cascade,
  shift_start  timestamptz not null,
  typed        jsonb not null,
  typed_by     text not null check (char_length(typed_by) between 1 and 120),
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  constraint kpi_check_typed_object check (jsonb_typeof(typed) = 'object')
);
create index kpi_check_typed_line_idx on kpi_check_typed (line_id, shift_start, id);
create index kpi_check_typed_tenant_idx on kpi_check_typed (tenant_id);
create index kpi_check_typed_created_by_idx on kpi_check_typed (created_by);

alter table kpi_check_typed enable row level security;
create policy tenant_isolation on kpi_check_typed for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table kpi_check_terms (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  line_id      uuid not null references line(id) on delete cascade,
  pilot_id     uuid,
  kind         text not null check (kind in ('limits', 'method')),
  body         jsonb not null,
  agreed_by    text not null check (char_length(agreed_by) between 1 and 120),
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  constraint kpi_check_terms_object check (jsonb_typeof(body) = 'object'),
  constraint kpi_check_terms_limits_have_pilot check (kind <> 'limits' or pilot_id is not null),
  -- FK checks bypass RLS: pairing tenant_id with the pilot stops terms pointing at another tenant's pilot
  constraint kpi_check_terms_pilot_fk foreign key (tenant_id, pilot_id)
    references pilot (tenant_id, id) on delete cascade
);
create index kpi_check_terms_line_idx on kpi_check_terms (line_id, kind, id);
create index kpi_check_terms_pilot_idx on kpi_check_terms (tenant_id, pilot_id);
create index kpi_check_terms_created_by_idx on kpi_check_terms (created_by);

alter table kpi_check_terms enable row level security;
create policy tenant_isolation on kpi_check_terms for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table kpi_check_note (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  line_id      uuid not null references line(id) on delete cascade,
  shift_start  timestamptz not null,
  metric       text not null check (metric in ('good', 'rejects', 'downtime_minutes', 'stops', 'availability', 'oee')),
  stance       text not null check (stance in ('right', 'wrong')),
  reason       text not null check (char_length(reason) between 1 and 1000),
  noted_by     text not null check (char_length(noted_by) between 1 and 120),
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now()
);
create index kpi_check_note_line_idx on kpi_check_note (line_id, shift_start, id);
create index kpi_check_note_tenant_idx on kpi_check_note (tenant_id);
create index kpi_check_note_created_by_idx on kpi_check_note (created_by);

alter table kpi_check_note enable row level security;
create policy tenant_isolation on kpi_check_note for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
