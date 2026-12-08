-- 0030 SOPs, one-point lessons and the skills matrix, per line (brief 95). Additive only.
--
--  * sop: one standard operating procedure or one-point lesson (kind 'sop' | 'opl') for ONE line, optionally one
--    machine and fault code. The document (hazards, PPE, tools, parts, steps with photos, cautions, key point) is
--    JSON shaped by rules.sop.SopDoc. Status draft -> in_review -> approved; rules.sop.check_sop decides whether a
--    draft may go to review or be approved (the API enforces it). source_* record where it came from (a resolved
--    incident or an approved problem report); draft_meta keeps what the AI drafted (model, label, cites per item,
--    what was dropped). One-point lessons are rows of kind 'opl': same versions, approval and sign-offs.
--  * sop_revision: every status change with a snapshot of the document; the approved snapshot of each version
--    stays retrievable after a reopen. Insert-only from the app.
--  * skill_person: a person on the line's crew (not necessarily an app user) and their shift.
--  * skill: what a line needs people to be able to do, derived from its machines and fault codes (rules.sop).
--  * person_skill: the CONFIRMED level 0-4 (aware .. can teach) of a person in a skill, who confirmed it and the
--    evidence they looked at. Levels are only written by a supervisor's confirmation; nothing is auto-promoted.
--  * sop_signoff: a person signed off on an approved SOP version (trained and observed), optionally by a trainer.
--    Sign-offs are evidence for the skills matrix.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table sop (
  id                 uuid primary key,                       -- UUIDv7 from the app
  tenant_id          uuid not null references tenant(id) on delete cascade,
  line_id            uuid not null references line(id) on delete cascade,
  machine_id         uuid references machine(id) on delete set null,
  fault_code         text check (length(fault_code) <= 100),
  kind               text not null check (kind in ('sop', 'opl')),
  status             text not null default 'draft' check (status in ('draft', 'in_review', 'approved')),
  title              text not null check (length(title) between 1 and 300),
  content            jsonb not null default '{}'::jsonb,     -- rules.sop.SopDoc
  source_incident_id uuid,                                   -- a resolved incident (brief 88), no FK: history stays
  source_report_id   uuid,                                   -- an approved 3D / 8D (brief 89)
  draft_meta         jsonb not null default '{}'::jsonb,     -- {ai_status, model, label, items: {path: {origin, cites}}, dropped}
  version            integer not null default 1 check (version >= 1),
  approved_by        uuid references auth.users(id) on delete set null,
  approved_at        timestamptz,
  created_by         uuid references auth.users(id) on delete set null,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  constraint sop_tenant_id_uniq unique (tenant_id, id),
  constraint sop_content_object check (jsonb_typeof(content) = 'object'),
  constraint sop_draft_meta_object check (jsonb_typeof(draft_meta) = 'object'),
  constraint sop_approved_has_time check (status <> 'approved' or approved_at is not null)
);
create index sop_line_idx on sop (tenant_id, line_id, id);
create index sop_line_fk_idx on sop (line_id);
create index sop_machine_idx on sop (machine_id);
create index sop_fault_idx on sop (tenant_id, machine_id, upper(fault_code)) where status = 'approved';
create index sop_incident_idx on sop (tenant_id, source_incident_id);
create index sop_report_idx on sop (tenant_id, source_report_id);
create index sop_approved_by_idx on sop (approved_by);
create index sop_created_by_idx on sop (created_by);

alter table sop enable row level security;
create policy tenant_isolation on sop for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table sop_revision (
  id           uuid primary key,                            -- UUIDv7 from the app
  tenant_id    uuid not null references tenant(id) on delete cascade,
  sop_id       uuid not null,
  version      integer not null check (version >= 1),
  from_status  text check (from_status in ('draft', 'in_review', 'approved')),
  to_status    text not null check (to_status in ('draft', 'in_review', 'approved')),
  reason       text check (length(reason) <= 1000),
  snapshot     jsonb,                                       -- {kind, title, content} at this change
  changed_by   uuid references auth.users(id) on delete set null,
  changed_at   timestamptz not null default now(),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a row pointing at another tenant's SOP
  foreign key (tenant_id, sop_id) references sop (tenant_id, id) on delete cascade
);
create index sop_revision_sop_idx on sop_revision (tenant_id, sop_id, id);
create index sop_revision_changed_by_idx on sop_revision (changed_by);
create unique index sop_revision_approved_uniq on sop_revision (sop_id, version) where to_status = 'approved';

alter table sop_revision enable row level security;
create policy tenant_isolation on sop_revision for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table skill_person (
  id          uuid primary key,                             -- UUIDv7 from the app
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  name        text not null check (length(name) between 1 and 120),
  shift       text not null default '' check (length(shift) <= 40),
  role        text check (length(role) <= 80),
  user_id     uuid references auth.users(id) on delete set null,   -- when the person uses the app
  active      boolean not null default true,
  created_at  timestamptz not null default now(),
  constraint skill_person_tenant_id_uniq unique (tenant_id, id)
);
create index skill_person_line_idx on skill_person (tenant_id, line_id, id);
create index skill_person_line_fk_idx on skill_person (line_id);
create index skill_person_user_idx on skill_person (user_id);

alter table skill_person enable row level security;
create policy tenant_isolation on skill_person for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table skill (
  id          uuid primary key,                             -- UUIDv7 from the app
  tenant_id   uuid not null references tenant(id) on delete cascade,
  line_id     uuid not null references line(id) on delete cascade,
  key         text not null check (length(key) between 1 and 200),    -- rules.sop.SkillDef.key
  name        text not null check (length(name) between 1 and 300),
  kind        text not null check (kind in ('machine', 'fault_code')),
  machine_id  uuid references machine(id) on delete cascade,
  fault_code  text check (length(fault_code) <= 100),
  created_at  timestamptz not null default now(),
  constraint skill_tenant_id_uniq unique (tenant_id, id),
  constraint skill_line_key_uniq unique (tenant_id, line_id, key)
);
create index skill_line_idx on skill (tenant_id, line_id, id);
create index skill_line_fk_idx on skill (line_id);
create index skill_machine_idx on skill (machine_id);

alter table skill enable row level security;
create policy tenant_isolation on skill for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table person_skill (
  id            uuid primary key,                           -- UUIDv7 from the app
  tenant_id     uuid not null references tenant(id) on delete cascade,
  person_id     uuid not null,
  skill_id      uuid not null,
  level         smallint not null check (level between 0 and 4),
  evidence      jsonb not null default '[]'::jsonb,         -- [rules.sop.SkillEvidence] seen when confirming
  note          text check (length(note) <= 1000),
  confirmed_by  uuid references auth.users(id) on delete set null,
  confirmed_at  timestamptz not null default now(),
  constraint person_skill_uniq unique (tenant_id, person_id, skill_id),
  constraint person_skill_evidence_array check (jsonb_typeof(evidence) = 'array'),
  foreign key (tenant_id, person_id) references skill_person (tenant_id, id) on delete cascade,
  foreign key (tenant_id, skill_id) references skill (tenant_id, id) on delete cascade
);
create index person_skill_skill_idx on person_skill (tenant_id, skill_id);
create index person_skill_confirmed_by_idx on person_skill (confirmed_by);

alter table person_skill enable row level security;
create policy tenant_isolation on person_skill for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table sop_signoff (
  id                 uuid primary key,                      -- UUIDv7 from the app
  tenant_id          uuid not null references tenant(id) on delete cascade,
  sop_id             uuid not null,
  sop_version        integer not null check (sop_version >= 1),
  person_id          uuid not null,
  trainer_person_id  uuid,
  note               text check (length(note) <= 1000),
  signed_by          uuid references auth.users(id) on delete set null,
  signed_at          timestamptz not null default now(),
  constraint sop_signoff_uniq unique (tenant_id, sop_id, sop_version, person_id),
  constraint sop_signoff_not_self check (trainer_person_id is null or trainer_person_id <> person_id),
  foreign key (tenant_id, sop_id) references sop (tenant_id, id) on delete cascade,
  foreign key (tenant_id, person_id) references skill_person (tenant_id, id) on delete cascade,
  foreign key (tenant_id, trainer_person_id) references skill_person (tenant_id, id) on delete cascade
);
create index sop_signoff_sop_idx on sop_signoff (tenant_id, sop_id);
create index sop_signoff_person_idx on sop_signoff (tenant_id, person_id);
create index sop_signoff_trainer_idx on sop_signoff (tenant_id, trainer_person_id);
create index sop_signoff_signed_by_idx on sop_signoff (signed_by);

alter table sop_signoff enable row level security;
create policy tenant_isolation on sop_signoff for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
