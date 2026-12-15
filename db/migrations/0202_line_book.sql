-- 0202 Line book (brief 202): one shared book per plant, with a page per plant, line and machine, plus free pages.
-- Additive only.
--
--  * book_page: a plant page, a line page, a machine page or a free page ("Night shift handbook"). Everyone in the plant
--    reads every page unless it is Restricted (owner, listed viewers and tenant admins only, like tickets in 0074).
--    A page is archived, never deleted.
--  * book_section: the current APPROVED content of one section. General sections are saved and published at once;
--    Controlled sections change only through a change request. book_section_version keeps every version.
--  * book_setting: per plant, which section types are General or Controlled and which teams (brief 200) must approve
--    each Controlled type (the approval matrix). Defaults live in store.line_book.
--  * book_change: a change request. It mirrors a Management of change request (brief 125, moc_request) on the line, so
--    the MOC register stays the audit of record; book_change_decision holds each team's answer (all required teams must
--    approve), book_change_event the comment thread.
--  * book_ack: "Changed: ..." notices and the "read and understood" acknowledgements, tracked like SOP sign-offs.
-- Read-only toward the plant: an approved setpoint is a record and an instruction to people. Nothing here writes to a
-- PLC, MES or CMMS.

create table book_setting (
  tenant_id  uuid not null references tenant(id) on delete cascade,
  plant_id   uuid not null references plant(id) on delete cascade,
  types      jsonb not null default '{}'::jsonb,
  updated_by uuid references auth.users(id) on delete set null,
  updated_at timestamptz not null default now(),
  primary key (tenant_id, plant_id)
);

create table book_page (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  plant_id        uuid not null references plant(id) on delete cascade,
  line_id         uuid references line(id) on delete cascade,
  machine_id      uuid references machine(id) on delete cascade,
  kind            text not null check (kind in ('plant', 'line', 'machine', 'free')),
  title           text not null check (char_length(title) between 1 and 200),
  owner_id        uuid references auth.users(id) on delete set null,
  owner_name      text check (char_length(owner_name) <= 120),
  restricted      boolean not null default false,
  viewers         uuid[] not null default '{}',
  archived_at     timestamptz,
  created_by      uuid references auth.users(id) on delete set null,
  created_by_name text check (char_length(created_by_name) <= 120),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now(),
  constraint book_page_place check (
    (kind = 'plant' and line_id is null and machine_id is null)
    or (kind = 'line' and line_id is not null and machine_id is null)
    or (kind = 'machine' and machine_id is not null)
    or (kind = 'free'))
);
create unique index book_page_plant_once on book_page (plant_id) where kind = 'plant';
create unique index book_page_line_once on book_page (line_id) where kind = 'line';
create unique index book_page_machine_once on book_page (machine_id) where kind = 'machine';
create index book_page_plant_idx on book_page (tenant_id, plant_id, updated_at desc);

create table book_section (
  id              uuid primary key,
  tenant_id       uuid not null references tenant(id) on delete cascade,
  page_id         uuid not null references book_page(id) on delete cascade,
  position        integer not null default 0,
  type            text not null check (char_length(type) between 1 and 40),
  title           text not null check (char_length(title) between 1 and 200),
  content_kind    text not null check (content_kind in ('rich_text', 'table', 'checklist', 'gallery', 'contacts', 'links')),
  content         jsonb not null default '{}'::jsonb,
  version         integer not null default 0 check (version >= 0),
  archived_at     timestamptz,
  updated_by_name text check (char_length(updated_by_name) <= 120),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
create index book_section_page_idx on book_section (tenant_id, page_id, position);

create table book_change (
  id                uuid primary key,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  plant_id          uuid not null references plant(id) on delete cascade,
  ref               text not null,
  kind              text not null check (kind in ('edit', 'make_general')),
  section_id        uuid references book_section(id) on delete cascade,
  page_id           uuid references book_page(id) on delete cascade,
  section_type      text not null check (char_length(section_type) between 1 and 40),
  status            text not null check (status in ('draft', 'in_review', 'approved', 'published', 'rejected',
                                                    'changes_requested', 'withdrawn')),
  title             text not null check (char_length(title) between 1 and 300),
  proposed_title    text check (char_length(proposed_title) <= 200),
  proposed_content  jsonb,
  base_version      integer not null default 0,
  reason            text not null default '' check (char_length(reason) <= 2000),
  impact            jsonb not null default '{}'::jsonb,
  effective_on      date,
  ticket_id         uuid references ticket(id) on delete set null,
  project_id        uuid references project(id) on delete set null,
  moc_id            uuid references moc_request(id) on delete set null,
  attachments       jsonb not null default '[]'::jsonb,
  required          jsonb not null default '[]'::jsonb,
  round             integer not null default 1,
  requested_by      uuid references auth.users(id) on delete set null,
  requested_by_name text not null check (char_length(requested_by_name) between 1 and 120),
  created_at        timestamptz not null default now(),
  submitted_at      timestamptz,
  decided_at        timestamptz,
  published_at      timestamptz,
  published_version integer,
  closed_reason     text check (char_length(closed_reason) <= 2000),
  updated_at        timestamptz not null default now(),
  constraint book_change_edit_has_section check (kind <> 'edit' or section_id is not null)
);
create index book_change_plant_idx on book_change (tenant_id, plant_id, status, updated_at desc);
create index book_change_section_idx on book_change (tenant_id, section_id);

create table book_section_version (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  section_id  uuid not null references book_section(id) on delete cascade,
  version     integer not null check (version >= 1),
  title       text not null,
  content     jsonb not null,
  summary     text not null default '' check (char_length(summary) <= 500),
  change_id   uuid references book_change(id) on delete set null,
  reverted_to integer,
  by_id       uuid references auth.users(id) on delete set null,
  by_name     text not null check (char_length(by_name) between 1 and 120),
  created_at  timestamptz not null default now(),
  unique (section_id, version)
);

create table book_change_decision (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  change_id  uuid not null references book_change(id) on delete cascade,
  round      integer not null default 1,
  team_id    uuid not null references team(id) on delete cascade,
  team_name  text not null,
  decision   text not null check (decision in ('approve', 'reject', 'changes')),
  comment    text check (char_length(comment) <= 2000),
  by_id      uuid references auth.users(id) on delete set null,
  by_name    text not null check (char_length(by_name) between 1 and 120),
  created_at timestamptz not null default now()
);
create index book_change_decision_idx on book_change_decision (tenant_id, change_id, round);

create table book_change_event (
  id         uuid primary key,
  tenant_id  uuid not null references tenant(id) on delete cascade,
  change_id  uuid not null references book_change(id) on delete cascade,
  kind       text not null check (kind in ('comment', 'state')),
  body       text not null check (char_length(body) between 1 and 4000),
  by_id      uuid references auth.users(id) on delete set null,
  by_name    text not null check (char_length(by_name) between 1 and 120),
  created_at timestamptz not null default now()
);
create index book_change_event_idx on book_change_event (tenant_id, change_id, created_at);

create table book_ack (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  plant_id    uuid not null references plant(id) on delete cascade,
  page_id     uuid not null references book_page(id) on delete cascade,
  section_id  uuid not null references book_section(id) on delete cascade,
  line_id     uuid references line(id) on delete cascade,
  version     integer not null,
  change_id   uuid references book_change(id) on delete set null,
  user_id     uuid not null references auth.users(id) on delete cascade,
  user_name   text not null check (char_length(user_name) between 1 and 120),
  headline    text not null check (char_length(headline) between 1 and 300),
  required    boolean not null default false,
  created_at  timestamptz not null default now(),
  seen_at     timestamptz,
  acked_at    timestamptz,
  unique (section_id, version, user_id)
);
create index book_ack_user_idx on book_ack (tenant_id, user_id) where acked_at is null;
create index book_ack_line_idx on book_ack (tenant_id, line_id) where required and acked_at is null;

alter table book_setting enable row level security;
alter table book_page enable row level security;
alter table book_section enable row level security;
alter table book_change enable row level security;
alter table book_section_version enable row level security;
alter table book_change_decision enable row level security;
alter table book_change_event enable row level security;
alter table book_ack enable row level security;

create policy tenant_isolation on book_setting for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_page for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_section for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_change for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_section_version for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_change_decision for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_change_event for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
create policy tenant_isolation on book_ack for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));

-- A Restricted page narrows who can read it: its owner, the viewers it lists and tenant admins. Security definer so the
-- check does not recurse into book_page's own policies. Sections and versions follow their page.
create or replace function book_page_visible(p_page uuid) returns boolean
language sql stable security definer set search_path = public as $$
  select exists (
    select 1 from book_page p
    where p.id = p_page
      and p.tenant_id in (select my_tenant_ids())
      and (
        not p.restricted
        or p.owner_id = auth.uid()
        or p.created_by = auth.uid()
        or auth.uid() = any(p.viewers)
        or p.tenant_id in (select my_admin_tenant_ids())
      )
  )
$$;

create policy restricted_visibility on book_page as restrictive for select to authenticated using (book_page_visible(id));
create policy restricted_visibility on book_section as restrictive for select to authenticated using (book_page_visible(page_id));
create policy restricted_visibility on book_section_version as restrictive for select to authenticated
  using (exists (select 1 from book_section s where s.id = section_id and book_page_visible(s.page_id)));
