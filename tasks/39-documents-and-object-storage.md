# 39 Documents: persist every upload and link it to what was extracted

Own: `packages/store/src/store/documents.py` (+ tests), `packages/jobqueue/src/jobqueue/storage_s3.py` (new
S3-compatible DocumentStore; works with Supabase Storage and AWS S3) (+ tests), changes to
`services/worker/src/worker/jobs.py` ONLY inside `ingest_into_machine` to create the document row and pass
document_id to devices.upsert_from_ingest. List wiring (store export, settings) under Integration notes.

- store.documents: create(s, kind, filename, sha256, size_bytes, storage_ref, uploaded_by) -> Document; get; list by
  machine/plant (paginated); dedupe by (tenant, sha256) returns the existing row. Uses the existing `document` table
  (0001); add migration 0006 only for genuinely missing columns (sha256, size_bytes, storage_ref) and explain.
- storage_s3: put/get with keys `<tenant_id>/<document_ref>`, server-side encryption on, content-type set, max size
  enforced, uses boto3 with endpoint_url/region/credentials from env (DOCUMENT_STORE=s3, S3_BUCKET, S3_ENDPOINT_URL...).
  `jobqueue.get_documents()` picks it when DOCUMENT_STORE=s3. Tests with moto (no network).
- Device rows now carry source_document_id; GET /devices/{id} already returns it.
- Tests: dedupe, tenant isolation (testcontainers), s3 roundtrip + tenant path jail (moto).
