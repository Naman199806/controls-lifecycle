-- 0228 Onboard every person in 15 minutes (brief 228). Additive only.
--
--  * onboarding_person: one row per person in the org chart (223): the invite, what they did, what they skipped and the
--    nudges. Keyed by org_person.id, so it follows the person when a temporary id becomes their user id.
--  * onboarding_change_request: "my patch is wrong". A person never edits the org chart; an admin does.
--  * onboarding_template: each department's starting template per plant, seeded once and editable.
--  * onboarding_champion: one champion per department per plant.
--  * onboarding_outbox: invite emails waiting for the worker. The body holds the invite link, so it is admin-only and is
--    emptied as soon as it is sent.
-- Tenant RLS on every table. Read-only toward PLCs, MES and CMMS.

create table onboarding_person (
  tenant_id        uuid not null references tenant(id) on delete cascade,
  person_id        uuid not null,
  invited_at       timestamptz,
  invited_by       uuid,
  invite_reason    text check (char_length(invite_reason) <= 300),
  invite_id        uuid references tenant_invite(id) on delete set null,
  signed_in_at     timestamptz,
  confirmed_at     timestamptz,
  numbers_seen_at  timestamptz,
  skipped          text[] not null default '{}' check (cardinality(skipped) <= 5),
  step3_done_at    timestamptz,
  step3_sample     boolean not null default false,
  step3_note       text check (char_length(step3_note) <= 500),
  nudges_sent      smallint not null default 0 check (nudges_sent between 0 and 2),
  last_nudge_at    timestamptz,
  created_at       timestamptz not null default now(),
  primary key (tenant_id, person_id),
  foreign key (tenant_id, person_id) references org_person (tenant_id, id) on update cascade on delete cascade
);
create index onboarding_person_invite_idx on onboarding_person (invite_id) where invite_id is not null;

create table onboarding_change_request (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  person_id    uuid not null,
  kind         text not null check (kind in ('line', 'machine', 'area', 'process', 'launch', 'department', 'team')),
  target_id    text check (char_length(target_id) <= 120),
  target_label text not null default '' check (char_length(target_label) <= 200),
  note         text not null check (char_length(note) between 1 and 500),
  status       text not null default 'open' check (status in ('open', 'done', 'dismissed')),
  created_at   timestamptz not null default now(),
  resolved_at  timestamptz,
  resolved_by  uuid,
  foreign key (tenant_id, person_id) references org_person (tenant_id, id) on update cascade on delete cascade
);
create index onboarding_change_request_idx on onboarding_change_request (tenant_id, status, created_at);
create index onboarding_change_request_person_idx on onboarding_change_request (tenant_id, person_id);

create table onboarding_template (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  plant_id       uuid not null references plant(id) on delete cascade,
  key            text not null check (char_length(key) between 1 and 60),
  department_key text not null check (department_key in ('plant_leadership', 'production', 'maintenance', 'quality',
                   'controls', 'process_engineering', 'continuous_improvement', 'npi')),
  title          text not null check (char_length(title) between 1 and 120),
  sections       jsonb not null check (jsonb_typeof(sections) = 'array'),
  updated_at     timestamptz not null default now(),
  updated_by     uuid,
  primary key (tenant_id, plant_id, key)
);
create index onboarding_template_plant_idx on onboarding_template (plant_id);

create table onboarding_champion (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  plant_id       uuid not null references plant(id) on delete cascade,
  department_key text not null check (department_key in ('plant_leadership', 'production', 'maintenance', 'quality',
                   'controls', 'process_engineering', 'continuous_improvement', 'npi')),
  person_id      uuid not null,
  named_at       timestamptz not null default now(),
  primary key (tenant_id, plant_id, department_key),
  foreign key (tenant_id, person_id) references org_person (tenant_id, id) on update cascade on delete cascade
);
create index onboarding_champion_person_idx on onboarding_champion (tenant_id, person_id);
create index onboarding_champion_plant_idx on onboarding_champion (plant_id);

create table onboarding_outbox (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  email      text not null check (char_length(email) between 3 and 320),
  subject    text not null check (char_length(subject) between 1 and 200),
  body       text check (char_length(body) <= 4000),
  created_at timestamptz not null default now(),
  sent_at    timestamptz,
  failed_at  timestamptz
);
create index onboarding_outbox_due_idx on onboarding_outbox (tenant_id, created_at) where sent_at is null and failed_at is null;

do $$
declare t text;
begin
  foreach t in array array['onboarding_person', 'onboarding_change_request', 'onboarding_template'] loop
    execute format('alter table %I enable row level security', t);
    execute format('create policy tenant_isolation on %I for all to authenticated '
                   'using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()))', t);
  end loop;
end $$;

alter table onboarding_champion enable row level security;
create policy tenant_read on onboarding_champion for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on onboarding_champion for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));

alter table onboarding_outbox enable row level security;
create policy admin_only on onboarding_outbox for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));
