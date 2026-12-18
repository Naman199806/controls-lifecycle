-- 0246 Papercuts (brief 264). Additive only.
--
--  * papercut: one line of friction a person flagged from the app, with the page and role it came from and an optional
--    screenshot of the app area (a small image data URL; inputs are masked in the browser before it is taken). An
--    admin sets a status and may reply; the reporter sees the reply. Reporters read their own rows; admins read all.
-- Read-only toward the plant: nothing is written to a PLC, MES or CMMS.

create table papercut (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  user_id        uuid not null references auth.users(id) on delete cascade,
  text           text not null check (char_length(text) between 1 and 500),
  page           text not null check (char_length(page) between 1 and 300),
  role           text not null check (char_length(role) between 1 and 60),
  screenshot     text check (screenshot is null or (char_length(screenshot) <= 400000 and screenshot like 'data:image/%;base64,%')),
  status         text not null default 'new' check (status in ('new', 'seen', 'planned', 'fixed', 'wont_fix')),
  reply          text check (reply is null or char_length(reply) between 1 and 1000),
  replied_by     uuid references auth.users(id) on delete set null,
  replied_at     timestamptz,
  reply_seen_at  timestamptz,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now()
);
create index papercut_tenant_idx on papercut (tenant_id, id desc);
create index papercut_user_idx on papercut (tenant_id, user_id, id desc);

alter table papercut enable row level security;
create policy tenant_isolation on papercut for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
