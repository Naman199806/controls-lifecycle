-- 0353 See it before you publish (brief 353). Additive only.
--
--  * line_layout.name / version_note: what a person calls a version and why, optional, and changeable after publishing.
--    (line_layout.note belongs to the drawing and is written by every save.)
--  * line_layout_review: a person who may draw but not publish sends a draft to someone who may. One is waiting per line:
--    sending again replaces it. It ends when that version (or a newer one) is published, or it is sent back.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

alter table line_layout add column name text not null default '' check (char_length(name) <= 60);
alter table line_layout add column version_note text not null default '' check (char_length(version_note) <= 300);

create table line_layout_review (
  id            uuid primary key,
  tenant_id     uuid not null references tenant(id) on delete cascade,
  line_id       uuid not null references line(id) on delete cascade,
  version       integer not null check (version >= 1),
  revision      integer not null check (revision >= 1),
  status        text not null default 'open' check (status in ('open', 'sent_back', 'published', 'replaced')),
  note          text not null default '' check (char_length(note) <= 300),
  reply         text not null default '' check (char_length(reply) <= 300),
  routed_to     uuid[] not null default '{}',
  requested_by  uuid references auth.users(id) on delete set null,
  requested_at  timestamptz not null default now(),
  decided_by    uuid references auth.users(id) on delete set null,
  decided_at    timestamptz
);
create unique index line_layout_review_one_open on line_layout_review (line_id) where status = 'open';
create index line_layout_review_line_idx on line_layout_review (tenant_id, line_id, requested_at desc);
create index line_layout_review_requested_by_idx on line_layout_review (requested_by);
create index line_layout_review_decided_by_idx on line_layout_review (decided_by);

alter table line_layout_review enable row level security;
create policy tenant_isolation on line_layout_review for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
