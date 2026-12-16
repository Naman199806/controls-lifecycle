-- 0226 Manager views (brief 226). Additive only.
--
-- one_on_one: the shared notes of a manager and one of their people, and when they last met. Only those two can read or
-- write the row (RLS); the API also checks that the manager is still above the person on the solid line.
-- weekly_note_optin: who asked for the weekly note about their subtree. Off unless a row says on.

create table one_on_one (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  leader_id   uuid not null references auth.users(id) on delete cascade,
  report_id   uuid not null references auth.users(id) on delete cascade,
  notes       text not null default '' check (char_length(notes) <= 8000),
  notes_by    uuid references auth.users(id) on delete set null,
  updated_at  timestamptz not null default now(),
  last_met_at timestamptz,
  primary key (tenant_id, leader_id, report_id),
  constraint one_on_one_two_people check (leader_id <> report_id)
);
create index one_on_one_report_idx on one_on_one (tenant_id, report_id);
create index one_on_one_leader_idx on one_on_one (leader_id);
create index one_on_one_report_user_idx on one_on_one (report_id);
create index one_on_one_notes_by_idx on one_on_one (notes_by);

alter table one_on_one enable row level security;

create policy the_two_people on one_on_one for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and auth.uid() in (leader_id, report_id))
  with check (tenant_id in (select my_tenant_ids()) and auth.uid() in (leader_id, report_id));

create table weekly_note_optin (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  enabled    boolean not null default false,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, user_id)
);
create index weekly_note_optin_user_idx on weekly_note_optin (user_id);

alter table weekly_note_optin enable row level security;

create policy own_row on weekly_note_optin for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
