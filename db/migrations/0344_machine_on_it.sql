-- 0344 "I'm on it" (brief 344). Additive only.
--
-- One row while somebody is helping at a machine; the row is deleted when they let go, when a lead does, or when the
-- machine has run again for 5 minutes. No history is kept on purpose: it says who is helping now and is never counted,
-- ranked or reported per person. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

create table machine_on_it (
  machine_id  uuid primary key references machine(id) on delete cascade,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  user_name   text not null check (char_length(user_name) between 1 and 120),
  taken_at    timestamptz not null default now()
);
create index machine_on_it_line_idx on machine_on_it (tenant_id, line_id);

alter table machine_on_it enable row level security;
create policy tenant_isolation on machine_on_it for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
