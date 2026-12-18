-- 0245 One calm inbox (brief 258). Additive only.
--
--  * inbox_item_state: one person's Done or Snooze on one inbox item. item_id is the inbox's own key ("alert:<id>",
--    "notification:<id>", "review:<id>", "change:<line>:<key>"); the items themselves live in their own tables, so
--    this holds only the person's choice and a short copy of the item (for the Done list). Done is kept 30 days, a
--    snooze until its time. Own rows only in the API; RLS keeps tenants apart.
-- Read-only toward the plant: nothing is written to a PLC, MES or CMMS.

create table inbox_item_state (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  item_id     text not null check (char_length(item_id) between 1 and 200),
  state       text not null check (state in ('done', 'snoozed')),
  until       timestamptz,
  snapshot    jsonb,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now(),
  unique (tenant_id, user_id, item_id),
  constraint inbox_item_state_snooze_has_time check (state <> 'snoozed' or until is not null)
);
create index inbox_item_state_user_idx on inbox_item_state (user_id);

alter table inbox_item_state enable row level security;
create policy tenant_isolation on inbox_item_state for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
