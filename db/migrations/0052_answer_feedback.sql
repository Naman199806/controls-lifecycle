-- 0052 Answer accuracy: checked citations, tech feedback and accuracy per line (brief 120). Additive only.
--
--  * answer_record: one answer shown to a person (troubleshoot, fault trace, voice, chat, line assistant), with
--    its citations and the result of the fixed checks (rules.answer_checks) run before it was shown.
--    question_key / answer_hash let the app see that the same answer to the same question was marked wrong
--    before, so it is not offered again unchanged.
--  * answer_feedback: a person's verdict on an answer: right | wrong | partly, with "what was wrong". One per
--    person per answer (a second verdict replaces the first). A "wrong" with a reason becomes a correction for
--    review on the machine's knowledge page (brief 106 knowledge_suggestion, linked by suggestion_id).
--  * accuracy_rollup: per line and week (Monday, UTC): answers, answers with every citation verified, rated,
--    right, wrong, partly. Recomputed from the two tables above whenever one of them changes for that week.
-- Read-only toward the plant: nothing here is written to a PLC, MES or CMMS.

create table answer_record (
  id               uuid primary key,                                   -- UUIDv7 from the app
  tenant_id        uuid not null references tenant(id) on delete cascade,
  feature          text not null
    check (feature in ('troubleshoot', 'fault_trace', 'voice', 'chat', 'line_assistant', 'copilot')),
  machine_id       uuid references machine(id) on delete cascade,
  line_id          uuid references line(id) on delete set null,       -- copied from the machine for the roll-up
  question         text not null check (char_length(question) between 1 and 2000),
  answer_text      text not null check (char_length(answer_text) between 1 and 20000),
  citations        jsonb not null default '[]'::jsonb,
  checks           jsonb not null default '{}'::jsonb,                 -- rules.answer_checks.AnswerChecks
  checks_version   text not null check (char_length(checks_version) <= 64),
  citation_count   integer not null default 0 check (citation_count >= 0),
  verified_count   integer not null default 0 check (verified_count >= 0),
  all_verified     boolean not null default false,
  changes_machine  boolean not null default false,
  question_key     text not null check (char_length(question_key) = 64),
  answer_hash      text not null check (char_length(answer_hash) = 64),
  period           date not null,                                      -- Monday of the week it was shown (UTC)
  request_id       text check (request_id is null or char_length(request_id) <= 64),
  created_by       uuid references auth.users(id) on delete set null,
  created_at       timestamptz not null default now(),
  constraint answer_record_citations_array check (jsonb_typeof(citations) = 'array'),
  constraint answer_record_checks_object check (jsonb_typeof(checks) = 'object'),
  constraint answer_record_size check (octet_length(citations::text) + octet_length(checks::text) <= 400000),
  constraint answer_record_counts check (verified_count <= citation_count),
  constraint answer_record_period_monday check (extract(isodow from period) = 1)
);
create index answer_record_line_period_idx on answer_record (tenant_id, line_id, period);
create index answer_record_machine_idx on answer_record (machine_id, id desc);
create index answer_record_repeat_idx on answer_record (tenant_id, question_key, answer_hash);
create index answer_record_line_fk_idx on answer_record (line_id);
create index answer_record_created_by_idx on answer_record (created_by);

alter table answer_record enable row level security;
create policy tenant_isolation on answer_record for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table answer_feedback (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  answer_id      uuid not null references answer_record(id) on delete cascade,
  verdict        text not null check (verdict in ('right', 'wrong', 'partly')),
  what_wrong     text check (what_wrong is null or char_length(what_wrong) between 1 and 2000),
  suggestion_id  uuid references knowledge_suggestion(id) on delete set null,
  created_by     uuid not null references auth.users(id) on delete cascade,
  created_at     timestamptz not null default now(),
  updated_at     timestamptz not null default now(),
  constraint answer_feedback_one_per_person unique (answer_id, created_by)
);
create index answer_feedback_answer_idx on answer_feedback (answer_id);
create index answer_feedback_suggestion_idx on answer_feedback (suggestion_id);
create index answer_feedback_created_by_idx on answer_feedback (created_by);
create index answer_feedback_wrong_idx on answer_feedback (tenant_id, verdict) where verdict = 'wrong';

alter table answer_feedback enable row level security;
create policy tenant_isolation on answer_feedback for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));

create table accuracy_rollup (
  id             uuid primary key,
  tenant_id      uuid not null references tenant(id) on delete cascade,
  line_id        uuid not null references line(id) on delete cascade,
  period         date not null check (extract(isodow from period) = 1),
  answers        integer not null default 0 check (answers >= 0),
  all_verified   integer not null default 0 check (all_verified >= 0),
  rated          integer not null default 0 check (rated >= 0),
  "right"        integer not null default 0 check ("right" >= 0),
  wrong          integer not null default 0 check (wrong >= 0),
  partly         integer not null default 0 check (partly >= 0),
  updated_at     timestamptz not null default now(),
  constraint accuracy_rollup_line_period_uniq unique (tenant_id, line_id, period),
  constraint accuracy_rollup_counts check (all_verified <= answers and rated <= answers
                                           and "right" + wrong + partly = rated)
);
create index accuracy_rollup_line_idx on accuracy_rollup (line_id, period);

alter table accuracy_rollup enable row level security;
create policy tenant_isolation on accuracy_rollup for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
