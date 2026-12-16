-- 0233 My lines (brief 233). Additive only.
--
-- owner_summary_optin: who asked for the Monday message about the lines they own. Off unless a row says on.

create table owner_summary_optin (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  enabled    boolean not null default false,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, user_id)
);
create index owner_summary_optin_user_idx on owner_summary_optin (user_id);

alter table owner_summary_optin enable row level security;

create policy own_row on owner_summary_optin for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
