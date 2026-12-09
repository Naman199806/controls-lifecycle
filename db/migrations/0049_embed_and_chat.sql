-- 0049 Where techs work: embeddable machine/line panels, Teams and Slack (brief 117). Additive only.
--
--  * embed_token: a view-only credential for one machine or one line, shown inside another tool (a CMMS side
--    panel or work-order tab, a Teams tab, an HMI browser). Only a SHA-256 of the token is kept; the plaintext
--    is shown once. allowed_origins are the https origins that may frame the panel (CSP frame-ancestors).
--    Expires, revocable; a revoked or expired token resolves to nothing.
--  * chat_install: the Racklore bot installed in one Teams tenant or Slack workspace. channel_lines maps a
--    channel id to one of our lines ({"<channel id>": {"line_id": "<uuid>", "name": "#line-4"}}). No secret is
--    stored: secret_ref names an env var (env:CHAT_...) that holds a per-workspace bot token, if any.
--  * chat_log: each question the bot was asked and what it replied (answer id, citations, status), with the
--    asker's display name only (no platform user id, no email). event_id makes a platform retry a no-op.
-- Read-only toward plant systems and the CMMS: nothing here is written anywhere but our own tables. The bot
-- posts only threaded replies to a question it was asked.

create table embed_token (
  id               uuid primary key,                                  -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  scope            text not null check (scope in ('machine', 'line')),
  machine_id       uuid references machine(id) on delete cascade,
  line_id          uuid references line(id) on delete cascade,
  token_hash       text not null check (token_hash ~ '^[0-9a-f]{64}$'),
  prefix           text not null check (char_length(prefix) between 4 and 16),
  label            text check (label is null or char_length(label) <= 200),
  allowed_origins  text[] not null default '{}',
  expires_at       timestamptz,
  revoked_at       timestamptz,
  last_used_at     timestamptz,
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  check ((scope = 'machine') = (machine_id is not null)),
  check ((scope = 'line') = (line_id is not null)),
  check (cardinality(allowed_origins) <= 20)
);
create unique index embed_token_hash_uidx on embed_token (token_hash);
create index embed_token_machine_idx on embed_token (machine_id, id);
create index embed_token_line_idx on embed_token (line_id, id);
create index embed_token_tenant_idx on embed_token (tenant_id, id);
create index embed_token_created_by_idx on embed_token (created_by);

alter table embed_token enable row level security;
create policy tenant_isolation on embed_token for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table chat_install (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  platform         text not null check (platform in ('teams', 'slack')),
  workspace_id     text not null check (char_length(workspace_id) between 1 and 100),
  workspace_name   text check (workspace_name is null or char_length(workspace_name) <= 200),
  channel_lines    jsonb not null default '{}'::jsonb,
  status           text not null default 'active' check (status in ('active', 'disabled')),
  secret_ref       text check (secret_ref is null or secret_ref ~ '^env:CHAT_[A-Z0-9_]{1,100}$'),
  installed_by     uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  check (jsonb_typeof(channel_lines) = 'object'),
  check (octet_length(channel_lines::text) <= 50000)
);
-- One workspace belongs to one company: the incoming event names the workspace, never our tenant.
create unique index chat_install_workspace_uidx on chat_install (platform, workspace_id);
create index chat_install_tenant_idx on chat_install (tenant_id, id);
create index chat_install_installed_by_idx on chat_install (installed_by);

alter table chat_install enable row level security;
create policy tenant_isolation on chat_install for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table chat_log (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  install_id       uuid not null references chat_install(id) on delete cascade,
  event_id         text not null check (char_length(event_id) between 1 and 200),
  channel_id       text not null check (char_length(channel_id) between 1 and 200),
  line_id          uuid references line(id) on delete set null,
  machine_id       uuid references machine(id) on delete set null,
  fault_code       text check (fault_code is null or char_length(fault_code) <= 100),
  question         text not null check (char_length(question) between 1 and 2000),
  asked_by         text check (asked_by is null or char_length(asked_by) <= 200),   -- display name only
  status           text not null default 'received'
    check (status in ('received', 'answered', 'not_covered', 'refused', 'unmapped', 'ambiguous', 'failed')),
  answer_id        uuid,
  answer           jsonb not null default '{}'::jsonb,
  reply_ref        text check (reply_ref is null or char_length(reply_ref) <= 200),
  created_at       timestamptz not null default now(),
  answered_at      timestamptz,
  check (octet_length(answer::text) <= 50000)
);
create unique index chat_log_event_uidx on chat_log (install_id, event_id);
create index chat_log_tenant_idx on chat_log (tenant_id, id desc);
create index chat_log_line_idx on chat_log (line_id);
create index chat_log_machine_idx on chat_log (machine_id);

alter table chat_log enable row level security;
create policy tenant_isolation on chat_log for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
