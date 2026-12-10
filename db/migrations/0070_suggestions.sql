-- 0070 One suggestions inbox (brief 154). Additive only.
--
--  * suggestion: one card a scheduled (weekly, per line) or on-demand run proposed from existing rules: repeat stops
--    worth a problem report, a PM to change, a spare at risk, what changed this week. kind, line, title, a
--    one-sentence why, the records it cites (citations: [{ref, label}]), the proposed action ({label, href}: the
--    page a person opens, pre-filled), the rule that decided it, and a status:
--      open -> accepted (a person opened the action) | rejected (with the person's reason) | expired (the finding
--      is no longer in the records, or no run refreshed it before expires_at; expired_reason says which).
--  * dedupe_key names the finding ("repeat_stop:<machine>:<fault>"). At most one OPEN card per finding per line
--    (partial unique index): a later run refreshes it instead of suggesting it twice.
--  * Nothing here is written to a PLC, MES or CMMS, and accepting a card changes nothing by itself: the person acts
--    on the page it opens.

create table suggestion (
  id              uuid primary key,                                   -- UUIDv7 from the app (sortable: newest last)
  tenant_id       uuid not null references tenant(id) on delete cascade,
  line_id         uuid not null references line(id) on delete cascade,
  kind            text not null check (kind in ('repeat_stop', 'pm_change', 'spare_at_risk', 'week_change')),
  dedupe_key      text not null check (char_length(dedupe_key) between 1 and 300),
  title           text not null check (char_length(btrim(title)) between 1 and 200),
  why             text not null check (char_length(btrim(why)) between 1 and 500),
  citations       jsonb not null default '[]'::jsonb check (jsonb_typeof(citations) = 'array'),
  action          jsonb not null check (jsonb_typeof(action) = 'object' and action ? 'href' and action ? 'label'),
  rule            text not null check (char_length(rule) between 1 and 500),
  status          text not null default 'open' check (status in ('open', 'accepted', 'rejected', 'expired')),
  reject_reason   text check (reject_reason is null or char_length(btrim(reject_reason)) between 1 and 500),
  expired_reason  text check (expired_reason is null or char_length(expired_reason) <= 200),
  decided_by      uuid references auth.users(id) on delete set null,
  decided_at      timestamptz,
  expires_at      timestamptz not null,
  last_seen_at    timestamptz not null default now(),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint suggestion_rejected_has_reason check (status <> 'rejected' or reject_reason is not null),
  constraint suggestion_decided check ((status in ('accepted', 'rejected')) = (decided_at is not null))
);
create unique index suggestion_open_uniq on suggestion (tenant_id, line_id, dedupe_key) where status = 'open';
create index suggestion_status_idx on suggestion (tenant_id, status, id);
create index suggestion_line_idx on suggestion (line_id, status, id);
create index suggestion_decided_by_idx on suggestion (decided_by);

alter table suggestion enable row level security;
create policy tenant_isolation on suggestion for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
