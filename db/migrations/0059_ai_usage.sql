-- 0059 AI cost and speed guardrails (brief 130). Additive only.
--
--  * ai_usage: one row per AI answer path: a model call, a cache hit (no tokens, no cost) or a budget fallback (the
--    model was not called). Usage and estimated cost only: prompts and answers are never stored here.
--    line_id is set when the call was about one line, so cost can be shown per line.
--  * ai_budget: one monthly cap per tenant (USD) and the percentage at which the app warns. No row = no cap.
-- Tenants read and add their own usage rows; rows are never updated or deleted by a tenant.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table ai_usage (
  id               uuid primary key,                                  -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid references line(id) on delete set null,
  feature          text not null check (char_length(feature) between 1 and 64),
  model            text not null check (char_length(model) between 1 and 128),
  input_tokens     integer not null default 0 check (input_tokens >= 0),
  output_tokens    integer not null default 0 check (output_tokens >= 0),
  cost_usd         numeric(12, 6) not null default 0 check (cost_usd >= 0),
  cache_hit        boolean not null default false,
  budget_fallback  boolean not null default false,
  latency_ms       integer not null default 0 check (latency_ms >= 0),
  at               timestamptz not null default now(),
  constraint ai_usage_one_outcome check (not (cache_hit and budget_fallback))
);
create index ai_usage_tenant_at_idx on ai_usage (tenant_id, at desc);
create index ai_usage_line_at_idx on ai_usage (line_id, at desc);

alter table ai_usage enable row level security;
create policy tenant_read on ai_usage for select to authenticated
  using (tenant_id in (select my_tenant_ids()));
create policy tenant_add on ai_usage for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()));

create table ai_budget (
  tenant_id        uuid primary key references tenant(id) on delete cascade,
  monthly_cap_usd  numeric(12, 2) not null check (monthly_cap_usd >= 0),
  alert_at_pct     integer not null default 80 check (alert_at_pct between 1 and 100),
  updated_by       uuid references auth.users(id) on delete set null,
  updated_at       timestamptz not null default now()
);
create index ai_budget_updated_by_idx on ai_budget (updated_by);

alter table ai_budget enable row level security;
create policy tenant_isolation on ai_budget for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
