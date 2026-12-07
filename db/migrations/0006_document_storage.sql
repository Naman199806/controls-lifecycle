-- Documents: persist every upload and link it to what was extracted (brief 39).
-- 0001 created `document` with kind, storage_path, status, uploaded_by. Genuinely missing:
--  * filename    the name the user uploaded (drives parser choice; shown in the UI)
--  * sha256      content hash, so re-uploading the same file returns the existing row
--  * size_bytes  for limits and display
-- storage_ref is NOT added: 0001's storage_path already holds the object key
-- (<tenant_id>/<document_ref>); store.documents exposes it as `storage_ref`.
-- Additive only: existing rows keep null in the new columns.

alter table document add column filename   text;
alter table document add column sha256     text
  check (sha256 is null or sha256 ~ '^[0-9a-f]{64}$');
alter table document add column size_bytes bigint
  check (size_bytes is null or size_bytes >= 0);

-- Dedupe per tenant. Partial so legacy rows without a hash never collide.
create unique index document_tenant_sha256_uidx on document (tenant_id, sha256)
  where sha256 is not null;
create index document_tenant_created_idx on document (tenant_id, created_at desc);
create index device_source_document_idx on device (source_document_id);
