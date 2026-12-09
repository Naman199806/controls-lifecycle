-- 0053 Line Hub: line main, personal workspaces, publish with review, stewards, away mode, handover (brief 121).
-- Additive only.
--
--  * Line main is the line's released library content (brief 106 library_item / library_revision): a merged change
--    request becomes a new released library revision, never a second copy. Every tenant member can read it.
--  * workspace_project / workspace_item: an engineer's own drafts, notes and experiments. Private to the owner, or
--    shared with named people (shared_with). Other members, admins included, never read them through RLS; the
--    handover functions below are the only way an admin sees (titles) and moves another person's items.
--  * change_request (+ _item, _review): "publish to line". Items are snapshotted into the request with the main
--    content they change and a readable diff, so reviewers read the request, not the private workspace.
--  * line_steward: owner, backups, reviewers per line, with away dates and a safety-reviewer flag. Review routing is
--    a fixed rule (rules.review_routing).
--  * handover: who moved what to whom when a person leaves; a member who still owns hub content can't be removed
--    from the tenant until a handover is done or an admin skipped it with a reason (trigger on tenant_member).
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table line_steward (
  id               uuid primary key,
  tenant_id        uuid not null references tenant(id) on delete cascade,
  line_id          uuid not null references line(id) on delete cascade,
  user_id          uuid not null references auth.users(id) on delete cascade,
  role             text not null check (role in ('owner', 'backup', 'reviewer')),
  display_name     text not null check (char_length(display_name) between 1 and 120),
  safety_reviewer  boolean not null default false,
  away_from        date,
  away_until       date,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint line_steward_one_role unique (line_id, user_id),
  constraint line_steward_away_order check (away_from is null or away_until is null or away_until >= away_from)
);
create unique index line_steward_one_owner on line_steward (line_id) where role = 'owner';
create index line_steward_tenant_line_idx on line_steward (tenant_id, line_id);
create index line_steward_user_idx on line_steward (user_id);

alter table line_steward enable row level security;
create policy tenant_isolation on line_steward for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table workspace_project (
  id           uuid primary key,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  owner_id     uuid not null references auth.users(id) on delete cascade,
  line_id      uuid references line(id) on delete set null,
  title        text not null check (char_length(title) between 1 and 200),
  horizon      text not null default 'short' check (horizon in ('short', 'long')),
  visibility   text not null default 'private' check (visibility in ('private', 'shared')),
  shared_with  uuid[] not null default '{}' check (cardinality(shared_with) <= 50),
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);
create index workspace_project_owner_idx on workspace_project (tenant_id, owner_id, id);
create index workspace_project_line_idx on workspace_project (line_id);

alter table workspace_project enable row level security;
create policy owner_or_shared_read on workspace_project for select to authenticated
  using (tenant_id in (select my_tenant_ids())
         and (owner_id = auth.uid() or (visibility = 'shared' and auth.uid() = any(shared_with))));
create policy owner_write on workspace_project for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid());
create policy owner_update on workspace_project for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid());

create table workspace_item (
  id                uuid primary key,
  tenant_id         uuid not null references tenant(id) on delete cascade,
  owner_id          uuid not null references auth.users(id) on delete cascade,
  line_id           uuid references line(id) on delete set null,
  machine_id        uuid references machine(id) on delete set null,
  project_id        uuid references workspace_project(id) on delete set null,
  kind              text not null check (kind in ('troubleshooting', 'sop', 'drawing', 'fmea', 'settings', 'contacts',
                                                  'pm_note', 'machine_knowledge', 'loto', 'note')),
  title             text not null check (char_length(title) between 1 and 300),
  body              text check (char_length(body) <= 50000),
  file_ref          text check (char_length(file_ref) <= 200),
  filename          text check (char_length(filename) <= 255),
  media_type        text check (char_length(media_type) <= 120),
  size_bytes        bigint check (size_bytes >= 0),
  sha256            text check (sha256 ~ '^[0-9a-f]{64}$'),
  tags              text[] not null default '{}' check (cardinality(tags) <= 20),
  visibility        text not null default 'private' check (visibility in ('private', 'shared')),
  shared_with       uuid[] not null default '{}' check (cardinality(shared_with) <= 50),
  status            text not null default 'draft' check (status in ('draft', 'in_review', 'published')),
  library_item_id   uuid references library_item(id) on delete set null,   -- the line-main item it publishes to
  source            text not null default 'workspace'
    check (source in ('workspace', 'personal_note', 'knowledge_suggestion', 'handover')),
  source_key        text check (char_length(source_key) <= 200),
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  constraint workspace_item_has_content check (body is not null or file_ref is not null),
  constraint workspace_item_shared_named check (visibility = 'private' or cardinality(shared_with) >= 1)
);
create index workspace_item_owner_idx on workspace_item (tenant_id, owner_id, id);
create index workspace_item_line_idx on workspace_item (line_id);
create index workspace_item_machine_idx on workspace_item (machine_id);
create index workspace_item_project_idx on workspace_item (project_id);
create index workspace_item_library_idx on workspace_item (library_item_id);
create index workspace_item_shared_idx on workspace_item using gin (shared_with);
create unique index workspace_item_source_uniq on workspace_item (tenant_id, source, source_key)
  where source_key is not null;

alter table workspace_item enable row level security;
create policy owner_or_shared_read on workspace_item for select to authenticated
  using (tenant_id in (select my_tenant_ids())
         and (owner_id = auth.uid() or (visibility = 'shared' and auth.uid() = any(shared_with))));
create policy owner_write on workspace_item for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid());
create policy owner_update on workspace_item for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and owner_id = auth.uid());

create table change_request (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  line_id        uuid not null references line(id) on delete cascade,
  author_id      uuid references auth.users(id) on delete set null,
  author_name    text not null check (char_length(author_name) between 1 and 120),
  title          text not null check (char_length(title) between 1 and 300),
  reason         text not null check (char_length(reason) between 1 and 2000),
  target         text not null default 'line_main' check (target = 'line_main'),
  source         text not null default 'workspace' check (source in ('workspace', 'floor_suggestion')),
  status         text not null default 'open'
    check (status in ('open', 'approved', 'changes_requested', 'merged', 'closed')),
  safety         boolean not null default false,
  safety_matched text[] not null default '{}',
  reviewers      uuid[] not null default '{}',                -- who may approve when it was (re)routed
  routing        jsonb not null default '{}'::jsonb,          -- rules.review_routing.Routing at (re)submission
  diff_summary   jsonb not null default '{}'::jsonb,          -- {"items": n, "added": n, "removed": n, "new": n}
  approved_by    uuid references auth.users(id) on delete set null,
  approver_name  text check (char_length(approver_name) between 1 and 120),
  covering_for   text check (char_length(covering_for) <= 120), -- the away owner the approver covered for
  merged_by      uuid references auth.users(id) on delete set null,
  merged_at      timestamptz,
  closed_reason  text check (char_length(closed_reason) <= 2000),
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint change_request_routing_object check (jsonb_typeof(routing) = 'object'),
  constraint change_request_merged_named check (status <> 'merged' or (approver_name is not null and merged_at is not null))
);
create index change_request_line_idx on change_request (tenant_id, line_id, id desc);
create index change_request_line_fk_idx on change_request (line_id);
create index change_request_author_idx on change_request (author_id);
create index change_request_open_idx on change_request (tenant_id, status) where status in ('open', 'changes_requested', 'approved');
create index change_request_reviewers_idx on change_request using gin (reviewers);

alter table change_request enable row level security;
create policy tenant_isolation on change_request for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table change_request_item (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  change_request_id  uuid not null references change_request(id) on delete cascade,
  workspace_item_id  uuid references workspace_item(id) on delete set null,
  library_item_id    uuid references library_item(id) on delete set null,   -- null: new to line main
  machine_id         uuid references machine(id) on delete set null,
  kind               text not null check (char_length(kind) between 1 and 40),
  title              text not null check (char_length(title) between 1 and 300),
  body               text check (char_length(body) <= 50000),
  file_ref           text check (char_length(file_ref) <= 200),
  filename           text check (char_length(filename) <= 255),
  media_type         text check (char_length(media_type) <= 120),
  size_bytes         bigint check (size_bytes >= 0),
  sha256             text check (sha256 ~ '^[0-9a-f]{64}$'),
  tags               text[] not null default '{}',
  before_body        text check (char_length(before_body) <= 50000),
  before_revision_id uuid references library_revision(id) on delete set null,
  diff               jsonb not null default '[]'::jsonb,
  revision_id        uuid references library_revision(id) on delete set null,  -- the released revision on merge
  position           integer not null default 0,
  constraint change_request_item_diff_array check (jsonb_typeof(diff) = 'array'),
  constraint change_request_item_has_content check (body is not null or file_ref is not null)
);
create index change_request_item_cr_idx on change_request_item (change_request_id, position);
create index change_request_item_ws_idx on change_request_item (workspace_item_id);
create index change_request_item_lib_idx on change_request_item (library_item_id);
create index change_request_item_machine_idx on change_request_item (machine_id);
create index change_request_item_before_idx on change_request_item (before_revision_id);
create index change_request_item_rev_idx on change_request_item (revision_id);

alter table change_request_item enable row level security;
create policy tenant_isolation on change_request_item for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table change_request_review (
  id                 uuid primary key,
  tenant_id          uuid not null references tenant(id) on delete cascade,
  change_request_id  uuid not null references change_request(id) on delete cascade,
  reviewer_id        uuid references auth.users(id) on delete set null,
  reviewer_name      text not null check (char_length(reviewer_name) between 1 and 120),
  decision           text not null check (decision in ('approve', 'request_changes', 'comment')),
  comment            text check (char_length(comment) <= 2000),
  covering_for       text check (char_length(covering_for) <= 120),
  created_at         timestamptz not null default now()
);
create index change_request_review_cr_idx on change_request_review (change_request_id, id);
create index change_request_review_reviewer_idx on change_request_review (reviewer_id);

alter table change_request_review enable row level security;
create policy tenant_isolation on change_request_review for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table handover (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  from_user      uuid not null,                                -- no FK: the record outlives the account
  to_user        uuid references auth.users(id) on delete set null,
  to_name        text check (char_length(to_name) <= 120),
  line_id        uuid references line(id) on delete set null,  -- null: every line
  skipped        boolean not null default false,
  reason         text check (char_length(reason) <= 2000),
  items_moved    jsonb not null default '{}'::jsonb,           -- {"workspace_items": [...], "change_requests": [...], ...}
  by_user        uuid references auth.users(id) on delete set null,
  at             timestamptz not null default now(),
  constraint handover_moved_object check (jsonb_typeof(items_moved) = 'object'),
  constraint handover_target_or_skip check ((skipped and reason is not null and to_user is null)
                                           or (not skipped and to_user is not null))
);
create index handover_tenant_from_idx on handover (tenant_id, from_user, at desc);
create index handover_to_idx on handover (to_user);
create index handover_line_idx on handover (line_id);
create index handover_by_idx on handover (by_user);

alter table handover enable row level security;
create policy tenant_isolation on handover for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

-- ---- handover: the only path that reads or moves another person's workspace ---------------------------

-- What a person owns in the caller's tenant (titles only for workspace items). Owners and admins only.
create or replace function line_hub_owned(p_tenant uuid, p_user uuid)
returns table (kind text, id uuid, title text, line_id uuid, detail text)
language plpgsql stable security definer set search_path = public as $$
begin
  if p_tenant not in (select my_admin_tenant_ids()) then
    raise exception 'LINE_HUB_ADMIN_ONLY' using errcode = '42501';
  end if;
  return query
    select 'workspace_item'::text, w.id, w.title, w.line_id, w.status
      from workspace_item w where w.tenant_id = p_tenant and w.owner_id = p_user
    union all
    select 'workspace_project'::text, p.id, p.title, p.line_id, p.horizon
      from workspace_project p where p.tenant_id = p_tenant and p.owner_id = p_user
    union all
    select 'change_request'::text, c.id, c.title, c.line_id, c.status
      from change_request c where c.tenant_id = p_tenant and c.author_id = p_user
       and c.status in ('open', 'changes_requested', 'approved')
    union all
    select 'stewardship'::text, s.id, s.role, s.line_id, s.display_name
      from line_steward s where s.tenant_id = p_tenant and s.user_id = p_user;
end $$;
revoke execute on function line_hub_owned(uuid, uuid) from public;
grant execute on function line_hub_owned(uuid, uuid) to authenticated, service_role;

-- Move everything a person owns on the tenant's lines (or one line) to another member. Nothing is deleted.
create or replace function line_hub_move(p_tenant uuid, p_from uuid, p_to uuid, p_line uuid, p_to_name text)
returns jsonb
language plpgsql volatile security definer set search_path = public as $$
declare
  ws uuid[]; pj uuid[]; cr uuid[]; st uuid[]; skipped_st uuid[]; rec record;
begin
  if p_tenant not in (select my_admin_tenant_ids()) then
    raise exception 'LINE_HUB_ADMIN_ONLY' using errcode = '42501';
  end if;
  if not exists (select 1 from tenant_member where tenant_id = p_tenant and user_id = p_to) then
    raise exception 'LINE_HUB_TARGET_NOT_MEMBER' using errcode = '22023';
  end if;
  with m as (
    update workspace_item set owner_id = p_to, updated_at = now(),
           shared_with = array_remove(shared_with, p_to),
           visibility = case when cardinality(array_remove(shared_with, p_to)) = 0 then 'private' else visibility end
     where tenant_id = p_tenant and owner_id = p_from and (p_line is null or line_id = p_line)
     returning id)
  select coalesce(array_agg(id), '{}') into ws from m;
  with m as (
    update workspace_project set owner_id = p_to, updated_at = now(),
           shared_with = array_remove(shared_with, p_to),
           visibility = case when cardinality(array_remove(shared_with, p_to)) = 0 then 'private' else visibility end
     where tenant_id = p_tenant and owner_id = p_from and (p_line is null or line_id = p_line)
     returning id)
  select coalesce(array_agg(id), '{}') into pj from m;
  with m as (
    update change_request set author_id = p_to, author_name = coalesce(nullif(p_to_name, ''), author_name),
           updated_at = now()
     where tenant_id = p_tenant and author_id = p_from and status in ('open', 'changes_requested', 'approved')
       and (p_line is null or line_id = p_line)
     returning id)
  select coalesce(array_agg(id), '{}') into cr from m;
  -- A stewardship moves to the new person. When they already have a role on that line, the leaver's row is
  -- removed instead, and if the leaver was the owner the new person becomes the owner (never two owners).
  with m as (
    update line_steward s set user_id = p_to, display_name = coalesce(nullif(p_to_name, ''), s.display_name),
           away_from = null, away_until = null, updated_at = now()
     where s.tenant_id = p_tenant and s.user_id = p_from and (p_line is null or s.line_id = p_line)
       and not exists (select 1 from line_steward o where o.line_id = s.line_id and o.user_id = p_to)
     returning id)
  select coalesce(array_agg(id), '{}') into st from m;
  skipped_st := '{}';
  for rec in select s.id, s.line_id, s.role from line_steward s
              where s.tenant_id = p_tenant and s.user_id = p_from and (p_line is null or s.line_id = p_line) loop
    delete from line_steward where id = rec.id;
    if rec.role = 'owner' then
      update line_steward set role = 'owner', updated_at = now() where line_id = rec.line_id and user_id = p_to;
    end if;
    skipped_st := skipped_st || rec.id;
  end loop;
  return jsonb_build_object('workspace_items', to_jsonb(ws), 'workspace_projects', to_jsonb(pj),
                            'change_requests', to_jsonb(cr), 'stewardships', to_jsonb(st || skipped_st));
end $$;
revoke execute on function line_hub_move(uuid, uuid, uuid, uuid, text) from public;
grant execute on function line_hub_move(uuid, uuid, uuid, uuid, text) to authenticated, service_role;

-- A reviewer's decision changes the status of the author's drafts in that request (and nothing else): back to
-- draft when changes are requested or the request is closed, published (linked to its line-main item) on merge.
create or replace function line_hub_item_status(p_cr uuid, p_status text) returns void
language plpgsql volatile security definer set search_path = public as $$
begin
  if p_status not in ('draft', 'in_review') then
    raise exception 'LINE_HUB_BAD_STATUS' using errcode = '22023';
  end if;
  update workspace_item w set status = p_status, updated_at = now()
    from change_request_item ci join change_request c on c.id = ci.change_request_id
   where ci.change_request_id = p_cr and ci.workspace_item_id = w.id and w.tenant_id = c.tenant_id
     and c.tenant_id in (select my_tenant_ids()) and w.status <> 'published';
end $$;
revoke execute on function line_hub_item_status(uuid, text) from public;
grant execute on function line_hub_item_status(uuid, text) to authenticated, service_role;

create or replace function line_hub_items_published(p_cr uuid) returns void
language plpgsql volatile security definer set search_path = public as $$
begin
  update workspace_item w set status = 'published', library_item_id = ci.library_item_id, updated_at = now()
    from change_request_item ci join change_request c on c.id = ci.change_request_id
   where ci.change_request_id = p_cr and ci.workspace_item_id = w.id and w.tenant_id = c.tenant_id
     and c.status = 'merged' and c.tenant_id in (select my_tenant_ids());
end $$;
revoke execute on function line_hub_items_published(uuid) from public;
grant execute on function line_hub_items_published(uuid) to authenticated, service_role;

-- Removing a member who still owns hub content needs a handover first (or an admin's recorded skip).
create or replace function line_hub_guard_member_removal() returns trigger
language plpgsql security definer set search_path = public as $$
begin
  if not exists (select 1 from tenant where id = old.tenant_id) then
    return old;                                      -- the whole tenant is being deleted
  end if;
  if not exists (select 1 from auth.users where id = old.user_id) then
    return old;                                      -- the account itself is being deleted
  end if;
  if exists (select 1 from handover h where h.tenant_id = old.tenant_id and h.from_user = old.user_id
                                         and h.skipped and h.line_id is null) then
    return old;
  end if;
  if exists (select 1 from workspace_item where tenant_id = old.tenant_id and owner_id = old.user_id
                                            and line_id is not null)
     or exists (select 1 from workspace_project where tenant_id = old.tenant_id and owner_id = old.user_id
                                                and line_id is not null)
     or exists (select 1 from change_request where tenant_id = old.tenant_id and author_id = old.user_id
                                             and status in ('open', 'changes_requested', 'approved'))
     or exists (select 1 from line_steward where tenant_id = old.tenant_id and user_id = old.user_id) then
    raise exception 'LINE_HUB_HANDOVER_REQUIRED: hand over this person''s line work before removing them'
      using errcode = 'P0001';
  end if;
  return old;
end $$;
create trigger line_hub_guard_member_removal before delete on tenant_member
  for each row execute function line_hub_guard_member_removal();
