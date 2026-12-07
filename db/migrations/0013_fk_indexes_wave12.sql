-- Covering indexes for foreign keys added in 0011/0012 (Supabase advisor: unindexed_foreign_keys).
create index if not exists walkdown_machine_idx on walkdown (machine_id);
create index if not exists walkdown_started_by_idx on walkdown (started_by);
create index if not exists walkdown_observation_observed_by_idx on walkdown_observation (observed_by);
create index if not exists walkdown_observation_tenant_idx on walkdown_observation (tenant_id);
create index if not exists work_order_import_imported_by_idx on work_order_import (imported_by);
create index if not exists work_order_import_source_doc_idx on work_order_import (source_document_id);
