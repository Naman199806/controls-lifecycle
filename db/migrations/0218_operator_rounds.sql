-- 0218 Operator rounds: clean, inspect, lubricate, tighten (brief 218). Additive only.
--
--  * The round template is NOT here: it is a controlled line-book section (type 'rounds'), so a change needs approval
--    and every version is kept in book_section_version.
--  * round_schedule: how often a template is done and by which team. Periods and due/late/skipped are computed, not stored.
--  * round_run: one finished round as the phone sent it. client_id is made on the phone: a retry stores once.
--  * round_finding: one abnormal answer of a run, with the ticket it went to.
--  * round_trend_link: a person ties "this checkpoint keeps failing" to a ticket or a project.
-- Tenant RLS like every tenant table. Read-only toward plant systems: nothing here writes to a PLC, MES or CMMS.

create table round_schedule (
  section_id  uuid primary key references book_section(id) on delete cascade,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  frequency   text not null check (frequency in ('shift', 'daily', 'weekly')),
  team_id     uuid references team(id) on delete set null,
  tz          text not null default 'UTC' check (char_length(tz) between 1 and 60),
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index round_schedule_plant_idx on round_schedule (tenant_id, plant_id);

create table round_run (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  plant_id      uuid not null references plant(id) on delete cascade,
  section_id    uuid not null references book_section(id) on delete cascade,
  version       integer not null check (version > 0),
  period_start  timestamptz,
  team_id       uuid references team(id) on delete set null,
  client_id     text not null check (char_length(client_id) between 1 and 80),
  started_at    timestamptz not null,
  finished_at   timestamptz not null,
  scanned       boolean not null default false,
  done_by       uuid references auth.users(id) on delete set null,
  done_by_name  text not null check (char_length(done_by_name) between 1 and 120),
  answers       jsonb not null,
  created_at    timestamptz not null default now()
);
create unique index round_run_client_uidx on round_run (tenant_id, client_id);
create index round_run_section_idx on round_run (tenant_id, section_id, finished_at desc);

create table round_finding (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  run_id         uuid not null references round_run(id) on delete cascade,
  section_id     uuid not null references book_section(id) on delete cascade,
  machine_id     uuid references machine(id) on delete set null,
  checkpoint_id  text not null check (char_length(checkpoint_id) between 1 and 40),
  label          text not null,
  answer         text not null,
  note           text check (note is null or char_length(note) <= 500),
  photo_ref      text check (photo_ref is null or char_length(photo_ref) <= 200),
  ticket_id      uuid references ticket(id) on delete set null,
  found_at       timestamptz not null
);
create index round_finding_section_idx on round_finding (tenant_id, section_id, checkpoint_id, found_at desc);

create table round_trend_link (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  section_id     uuid not null references book_section(id) on delete cascade,
  machine_id     uuid references machine(id) on delete cascade,
  checkpoint_id  text not null check (char_length(checkpoint_id) between 1 and 40),
  ticket_id      uuid references ticket(id) on delete cascade,
  project_id     uuid references project(id) on delete cascade,
  created_by     uuid references auth.users(id) on delete set null,
  created_at     timestamptz not null default now(),
  constraint round_trend_link_one_target check ((ticket_id is null) <> (project_id is null))
);
create index round_trend_link_idx on round_trend_link (tenant_id, section_id, checkpoint_id);

alter table round_schedule enable row level security;
create policy tenant_isolation on round_schedule for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table round_run enable row level security;
create policy tenant_isolation on round_run for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table round_finding enable row level security;
create policy tenant_isolation on round_finding for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
alter table round_trend_link enable row level security;
create policy tenant_isolation on round_trend_link for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
