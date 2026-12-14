-- 0201 Projects as boards, tables and timelines (brief 201). Additive only.
--
--  * project gains `goal` and `board` (jsonb: statuses with WIP limits, custom field definitions, template, scope
--    "line" | "plant" with the lines it covers, shutdown windows). A plant-wide project keeps a home line_id (the
--    brief 124 routes keep working) and lists the other lines in board.line_ids.
--  * project_item: the work inside a project. A ticket (brief 195, ticket_id) or a draft (no ticket yet; it can be turned
--    into a ticket). The item holds its status INSIDE the project; ticket fields are read live from the ticket.
--  * project_view: saved, named, per project: board | table | timeline with filters, grouping and sort.
--  * project_status_post: the owner's status update (on track / at risk / off track + a note).
--  * ticket.project_id (brief 195 left it open) now points at project.
-- Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

alter table project add column goal text not null default '' check (char_length(goal) <= 1000);
alter table project add column board jsonb not null default '{}'::jsonb;

alter table ticket add constraint ticket_project_fk foreign key (project_id) references project(id) on delete set null;
create index ticket_project_idx on ticket (tenant_id, project_id) where project_id is not null;

create table project_item (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  project_id   uuid not null references project(id) on delete cascade,
  ticket_id    uuid references ticket(id) on delete set null,
  title        text not null check (char_length(title) between 1 and 200),
  status       text not null check (char_length(status) between 1 and 40),
  owner_name   text check (char_length(owner_name) <= 120),
  assignee_name text check (char_length(assignee_name) <= 120),
  team         text not null default '' check (char_length(team) <= 80),
  kind         text not null default 'task' check (char_length(kind) <= 40),
  priority     text not null default 'normal' check (priority in ('urgent', 'high', 'normal', 'low')),
  line_id      uuid references line(id) on delete set null,
  machine_id   uuid references machine(id) on delete set null,
  start_on     date,
  due_on       date,
  milestone_id uuid references project_milestone(id) on delete set null,
  estimate_h   numeric(8, 2) check (estimate_h is null or estimate_h >= 0),
  cost         numeric(14, 2) check (cost is null or cost >= 0),
  custom       jsonb not null default '{}'::jsonb,
  position     double precision not null default 0,
  created_by   uuid references auth.users(id) on delete set null,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now(),
  constraint project_item_dates_order check (start_on is null or due_on is null or due_on >= start_on)
);
create unique index project_item_ticket_once on project_item (project_id, ticket_id) where ticket_id is not null;
create index project_item_project_idx on project_item (tenant_id, project_id, status, position);
create index project_item_ticket_idx on project_item (tenant_id, ticket_id) where ticket_id is not null;

create table project_view (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  project_id  uuid not null references project(id) on delete cascade,
  name        text not null check (char_length(name) between 1 and 80),
  layout      text not null check (layout in ('board', 'table', 'timeline')),
  config      jsonb not null default '{}'::jsonb,
  position    integer not null default 0,
  created_by  uuid references auth.users(id) on delete set null,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);
create index project_view_project_idx on project_view (tenant_id, project_id, position);

create table project_status_post (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  project_id  uuid not null references project(id) on delete cascade,
  health      text not null check (health in ('on_track', 'at_risk', 'off_track')),
  note        text not null default '' check (char_length(note) <= 2000),
  author_id   uuid references auth.users(id) on delete set null,
  author_name text not null check (char_length(author_name) between 1 and 120),
  created_at  timestamptz not null default now()
);
create index project_status_post_idx on project_status_post (tenant_id, project_id, created_at desc);

alter table project_item enable row level security;
alter table project_view enable row level security;
alter table project_status_post enable row level security;
create policy tenant_isolation on project_item for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on project_view for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on project_status_post for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
