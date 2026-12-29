-- 0371 A plant PC key opens its own lines (brief 371).
--
--  * api_key.line_ids: the lines a collector key serves. NULL = every line (keys made before this, and keys that are
--    not a collector's). An empty array opens no line, so a deleted line never widens a key.
--  * api_key_line_sent: which lines each collector key really sent for, to propose them when an old key is tied.
--  * api_key_job: which key sent which upload job, so a tied key reads only its own.
--  * fleet_collector.key_id: the key a plant PC checks in with.
--  * chat_install: a workspace is unique per company, not across companies, so connecting one answers the same
--    whether another company holds it. The oldest install of a workspace is the one that receives its messages.
-- Read-only toward plant systems. New tenant tables, usual RLS.

alter table api_key add column line_ids uuid[];

create table api_key_line_sent (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  key_id     uuid not null references api_key(id) on delete cascade,
  line_id    uuid not null references line(id) on delete cascade,
  last_at    timestamptz not null default now(),
  primary key (key_id, line_id)
);
create index api_key_line_sent_tenant_idx on api_key_line_sent (tenant_id);
create index api_key_line_sent_line_idx on api_key_line_sent (line_id);
alter table api_key_line_sent enable row level security;
create policy tenant_isolation on api_key_line_sent for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table api_key_job (
  tenant_id   uuid not null references tenant(id) on delete cascade,
  job_id      text not null check (length(job_id) between 1 and 100),
  key_id      uuid not null references api_key(id) on delete cascade,
  created_at  timestamptz not null default now(),
  primary key (key_id, job_id)
);
create index api_key_job_tenant_idx on api_key_job (tenant_id);
alter table api_key_job enable row level security;
create policy tenant_isolation on api_key_job for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

alter table fleet_collector add column key_id uuid references api_key(id) on delete set null;
create index fleet_collector_key_idx on fleet_collector (key_id);

drop index chat_install_workspace_uidx;
create unique index chat_install_tenant_workspace_uidx on chat_install (tenant_id, platform, workspace_id);
create index chat_install_workspace_idx on chat_install (platform, workspace_id, created_at);
