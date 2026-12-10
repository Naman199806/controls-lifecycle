-- 0065 Founder pipeline (brief 142). Additive only.
--
--  * pipeline_prospect: one row per organisation the founder reaches out to (a plant, a manufacturing group such
--    as an MEP centre or an SME/ISA chapter, an integrator, an investor intro): the person and role, city/state,
--    where the lead came from, notes, and the next action with its date.
--  * Stage. The founder sets only the first two stages by hand (`stage`: contacted -> conversation held, with
--    `conversation_on`), or parks a prospect as "not now" with a reason. Every later stage comes from a linked
--    record, never typed: the letter of intent (design_partner_loi, brief 135: sent, signed), the pilot plan
--    (plan, briefs 115/116: pilot clock started) and the case study (case_study, brief 136: approved). The API
--    derives the shown stage from those rows on every read (store.pipeline.stage_of), so it moves forward the
--    moment one of them changes, and the deck counts come from the same rows.
--  * A record links to at most one prospect (unique partial indexes), so a letter or pilot is never counted twice.
--
-- A founder table, not a tenant table: there is no tenant_id. RLS is on with NO policy for `authenticated` or
-- `anon`, and their grants are revoked, so no plant user can read or write a row. Only platform admins reach it,
-- through the API's admin-scoped routes, which use the service role.
-- Racklore never sends anything to a prospect, and nothing here writes to a PLC, MES or CMMS.

create table pipeline_prospect (
  id                uuid primary key,                                     -- UUIDv7 from the app
  organisation      text not null check (char_length(btrim(organisation)) between 1 and 200),
  kind              text not null
    check (kind in ('plant', 'manufacturing_group', 'integrator', 'investor_intro')),
  person_name       text check (person_name is null or char_length(person_name) <= 200),
  person_role       text check (person_role is null or char_length(person_role) <= 200),
  city              text check (city is null or char_length(city) <= 120),
  state             text check (state is null or char_length(state) <= 120),
  source            text check (source is null or char_length(source) <= 200),
  notes             text check (notes is null or char_length(notes) <= 4000),
  stage             text not null default 'contacted' check (stage in ('contacted', 'conversation_held')),
  conversation_on   date,
  not_now_reason    text check (not_now_reason is null or char_length(btrim(not_now_reason)) between 1 and 500),
  not_now_on        date,
  next_action       text check (next_action is null or char_length(next_action) <= 300),
  next_action_on    date,
  loi_id            uuid references design_partner_loi(id) on delete set null,
  plan_id           uuid references plan(id) on delete set null,
  case_study_id     uuid references case_study(id) on delete set null,
  created_by        uuid,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now(),
  check (stage <> 'conversation_held' or conversation_on is not null),
  check ((not_now_reason is null) = (not_now_on is null))
);
create unique index pipeline_prospect_loi_uniq on pipeline_prospect (loi_id) where loi_id is not null;
create unique index pipeline_prospect_plan_uniq on pipeline_prospect (plan_id) where plan_id is not null;
create unique index pipeline_prospect_case_study_uniq on pipeline_prospect (case_study_id)
  where case_study_id is not null;
create index pipeline_prospect_next_idx on pipeline_prospect (next_action_on) where next_action_on is not null;

alter table pipeline_prospect enable row level security;
alter table pipeline_prospect force row level security;
-- No policy on purpose: platform admins only, through the service role (which bypasses RLS).
revoke all on pipeline_prospect from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on pipeline_prospect from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on pipeline_prospect from authenticated';
  end if;
end $$;
