-- 0219 The operations role (brief 219). Additive only.
--
-- Who may open the company-wide roll-up (and every plant's view) besides tenant owners and admins. It is a grant an
-- admin gives, not a persona a person picks for themselves. Read-only toward plant systems.

create table operations_member (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  user_id    uuid not null references auth.users(id) on delete cascade,
  granted_by uuid references auth.users(id) on delete set null,
  created_at timestamptz not null default now(),
  primary key (tenant_id, user_id)
);
create index operations_member_user_idx on operations_member (user_id);
create index operations_member_granted_by_idx on operations_member (granted_by);

alter table operations_member enable row level security;

create policy tenant_read on operations_member for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy admin_write on operations_member for all to authenticated
  using (tenant_id in (select my_admin_tenant_ids())) with check (tenant_id in (select my_admin_tenant_ids()));
