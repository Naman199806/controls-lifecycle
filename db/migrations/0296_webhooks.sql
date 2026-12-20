-- 0296 An API other systems can build on (brief 296). EXPAND step only: nothing is renamed, altered or dropped.
--
--  * webhook_subscription: a URL a tenant admin registered, the events it wants, and the signing secret. The secret is
--    shown once, when the subscription is created; the API never returns it again. It is stored (not hashed) because
--    every delivery is signed with it (HMAC-SHA256). Tenant RLS keeps it inside the tenant.
--  * webhook_event: one row per thing that happened (stop.started, stop.ended, oee.shift_closed, alert.raised,
--    work_order.changed, handover.signed). (tenant, type, source_key) is unique, so scanning the same facts twice never
--    creates a second event.
--  * webhook_delivery: one row per (subscription, event): status, attempts, next retry, and the last answer. This is the
--    delivery log; "replay" puts a delivery back to pending.
--  * webhook_scan_state: how far the event scan has read, per tenant and event type.
-- Outbound only, and only our own facts: nothing here writes to a PLC, MES or CMMS.

create table webhook_subscription (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  url         text not null check (char_length(url) between 8 and 2000 and url ~* '^https?://'),
  events      text[] not null check (cardinality(events) between 1 and 12),
  secret      text not null check (char_length(secret) between 16 and 200),
  description text not null default '' check (char_length(description) <= 300),
  active      boolean not null default true,
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now()
);
create index webhook_subscription_tenant_idx on webhook_subscription (tenant_id, created_at desc, id);
create index webhook_subscription_creator_idx on webhook_subscription (created_by);

create table webhook_event (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  type         text not null check (type in ('stop.started', 'stop.ended', 'oee.shift_closed', 'alert.raised',
                                             'work_order.changed', 'handover.signed')),
  source_key   text not null check (char_length(source_key) between 1 and 300),
  occurred_at  timestamptz not null,
  payload      jsonb not null check (jsonb_typeof(payload) = 'object'),
  created_at   timestamptz not null default now(),
  constraint webhook_event_once unique (tenant_id, type, source_key)
);
create index webhook_event_tenant_idx on webhook_event (tenant_id, created_at desc, id);

create table webhook_delivery (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  subscription_id  uuid not null references webhook_subscription(id) on delete cascade,
  event_id         uuid not null references webhook_event(id) on delete cascade,
  status           text not null default 'pending' check (status in ('pending', 'delivered', 'failed')),
  attempts         integer not null default 0 check (attempts >= 0),
  next_attempt_at  timestamptz,
  last_status      integer,
  last_error       text check (last_error is null or char_length(last_error) <= 500),
  log              jsonb not null default '[]'::jsonb check (jsonb_typeof(log) = 'array'),
  created_at       timestamptz not null default now(),
  delivered_at     timestamptz,
  constraint webhook_delivery_once unique (subscription_id, event_id)
);
create index webhook_delivery_tenant_idx on webhook_delivery (tenant_id, created_at desc, id);
create index webhook_delivery_due_idx on webhook_delivery (next_attempt_at) where status = 'pending';
create index webhook_delivery_event_idx on webhook_delivery (event_id);

create table webhook_scan_state (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  type        text not null,
  watermark   timestamptz not null,
  primary key (tenant_id, type)
);

alter table webhook_subscription enable row level security;
create policy tenant_isolation on webhook_subscription for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
alter table webhook_event enable row level security;
create policy tenant_isolation on webhook_event for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
alter table webhook_delivery enable row level security;
create policy tenant_isolation on webhook_delivery for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
alter table webhook_scan_state enable row level security;
create policy tenant_isolation on webhook_scan_state for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
