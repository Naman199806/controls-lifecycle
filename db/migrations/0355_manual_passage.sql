-- 0355 Find it in the manual in my own words (brief 355). Additive only.
--
--  * manual_passage: a few lines of one manual page and their embedding, written when the file is read and only while
--    the company's AI setting is on. Search by meaning uses it; search by words does not need it.
--    `model` names the embedding model: vectors of different models are never compared, so the column has no fixed
--    size. A machine has a handful of manuals, so the nearest passages are found by reading those rows (no ANN index).
--  * Derived data: it goes with its document, and the company export leaves the vectors out.
--  * catalog_part.embedding (0001) is not used by this and is left as it is.
-- Tenant RLS like every tenant table. Read-only toward plant systems.

create table manual_passage (
  tenant_id    uuid not null references tenant(id) on delete cascade,
  document_id  uuid not null references document(id) on delete cascade,
  model        text not null check (char_length(model) between 1 and 100),
  page         integer not null check (page > 0),
  line         integer not null check (line >= 0),
  text         text not null check (char_length(text) between 1 and 2000),
  embedding    vector not null,
  created_at   timestamptz not null default now(),
  primary key (document_id, model, page, line)
);

create index manual_passage_tenant_idx on manual_passage (tenant_id, document_id);

alter table manual_passage enable row level security;
-- The document check: foreign keys are not subject to RLS, so another company's document must be refused here.
create policy tenant_isolation on manual_passage for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids())
              and exists (select 1 from document d where d.id = document_id and d.tenant_id = manual_passage.tenant_id));
