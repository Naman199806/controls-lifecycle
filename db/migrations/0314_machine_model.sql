-- 0314 Machine models in 3D (brief 314): the light GLB a machine is drawn with. Additive only.
--
--  * machine_model: at most one row per machine. state, error and source_* describe the latest upload; lods, size_mm
--    and built_at describe the latest conversion that worked, so the old picture stays until a new one is ready.
--    The files live in the document store; this holds their refs. Read-only toward plant systems.

create table machine_model (
  tenant_id      uuid not null references tenant(id) on delete cascade,
  machine_id     uuid not null references machine(id) on delete cascade,
  file_name      text not null check (char_length(file_name) between 1 and 200),
  source_ref     text not null,
  source_sha256  text not null,
  source_bytes   integer not null check (source_bytes >= 0),
  state          text not null default 'queued' check (state in ('queued', 'ready', 'failed')),
  error_code     text,
  error          text,
  job_id         text,
  lods           jsonb not null default '[]'::jsonb check (jsonb_typeof(lods) = 'array'),
  size_mm        jsonb,
  built_at       timestamptz,
  uploaded_by    uuid references auth.users(id) on delete set null,
  uploaded_at    timestamptz not null default now(),
  primary key (tenant_id, machine_id)
);
create index machine_model_machine_idx on machine_model (machine_id);
create index machine_model_uploaded_by_idx on machine_model (uploaded_by);

alter table machine_model enable row level security;
create policy tenant_isolation on machine_model for all to authenticated
  using (tenant_id in (select my_tenant_ids())) with check (tenant_id in (select my_tenant_ids()));
