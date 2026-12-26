-- 0356 Fast search in big manuals (brief 356). Additive only.
--
--  * manual_words: one row per manual: each page's lines and the words the search reads from them, worked out once
--    when the file is read (or by the worker's background job for manuals read before). It is kept beside
--    manual_passage (0355), not in it: words must be there with AI off, and a passage row needs an embedding.
--    `version` names the word rules; a row of another version is ignored and worked out again.
--    `pages` is null when the file could not be read; `tried_at` lets the job try it again later.
--  * Derived data: it goes with its document. A row is searched only under its company's RLS.
-- Read-only toward plant systems.

create table manual_words (
  document_id  uuid primary key references document(id) on delete cascade,
  tenant_id    uuid not null references tenant(id) on delete cascade,
  version      text not null check (char_length(version) between 1 and 40),
  pages        jsonb check (pages is null or jsonb_typeof(pages) = 'array'),
  tried_at     timestamptz not null default now()
);

create index manual_words_tenant_idx on manual_words (tenant_id, document_id);

alter table manual_words enable row level security;
-- The document check: foreign keys are not subject to RLS, so another company's document must be refused here.
create policy tenant_isolation on manual_words for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids())
              and exists (select 1 from document d where d.id = document_id and d.tenant_id = manual_words.tenant_id));
