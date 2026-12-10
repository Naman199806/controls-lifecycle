-- 0067 Job status in Postgres for JOBS_MODE=inline (brief 151). Additive only.
--
-- On the free Render tier the API sleeps after 15 idle minutes and may restart at any time. With inline jobs the
-- status lived in process memory, so a job running at that moment vanished: the uploader saw a spinner, then nothing.
-- With DATABASE_URL set and no Redis, the inline API now keeps job status here instead:
--  * job_status: one row per job. `params` are the job's own arguments (document_ref, filename, ids), never file
--    contents, so a restart can re-queue the job once (`attempts`) when its kind is idempotent by file hash.
--    Jobs left 'queued' or 'running' at start-up become 'queued' again (re-queued) or 'interrupted' (upload again).
--  * job_idempotency: Idempotency-Key -> job id for 24 h, per tenant, so a client retry is the same job.
--
-- Written only by the API process through the service role (which bypasses RLS). Plant users may read their own
-- tenant's rows; they cannot write them.
-- The tenant column is `tenant` (text), not `tenant_id` (uuid): the jobqueue contract carries the tenant as a string
-- (dev mode uses 'dev-tenant'), and the tenant export / documented deletion sweep (store.audit) compares every
-- `tenant_id` column with a uuid. Deleting a tenant still removes its job rows, through the trigger at the end.
-- Read-only toward plant systems: nothing here describes or triggers a write to a PLC, MES or CMMS.

create table job_status (
  job_id          uuid primary key,                                     -- UUIDv7 from jobqueue
  tenant          text not null check (char_length(tenant) between 1 and 64),
  kind            text not null check (char_length(kind) between 1 and 64),
  state           text not null check (state in ('queued', 'running', 'succeeded', 'failed', 'interrupted')),
  request_id      text not null check (char_length(request_id) <= 128),
  params          jsonb check (params is null or (jsonb_typeof(params) = 'object' and octet_length(params::text) <= 16000)),
  result          jsonb,
  error           jsonb check (error is null or jsonb_typeof(error) = 'object'),
  attempts        integer not null default 0 check (attempts between 0 and 10),
  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);
-- Start-up sweep: only unfinished jobs. Retention sweep: finished jobs by age.
create index job_status_unfinished_idx on job_status (created_at) where state in ('queued', 'running');
create index job_status_updated_idx on job_status (updated_at);

create table job_idempotency (
  tenant          text not null check (char_length(tenant) between 1 and 64),
  key             text not null check (char_length(key) between 1 and 200),
  job_id          uuid not null,
  claimed_at      timestamptz not null default now(),
  primary key (tenant, key)
);

alter table job_status enable row level security;
alter table job_status force row level security;
create policy tenant_read on job_status for select to authenticated
  using (tenant in (select t::text from my_tenant_ids() t));

alter table job_idempotency enable row level security;
alter table job_idempotency force row level security;
create policy tenant_read on job_idempotency for select to authenticated
  using (tenant in (select t::text from my_tenant_ids() t));

revoke all on job_status, job_idempotency from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on job_status, job_idempotency from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on job_status, job_idempotency from authenticated';
    execute 'grant select on job_status, job_idempotency to authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant select, insert, update, delete on job_status, job_idempotency to service_role';
  end if;
end $$;

-- Documented tenant deletion (docs/compliance/retention.md) removes job rows too: they can hold results.
-- security definer: whoever may delete the tenant may not write these tables directly (plant users cannot).
create or replace function job_status_forget_tenant() returns trigger
  language plpgsql security definer set search_path from current as $$
begin
  delete from job_status where tenant = old.id::text;
  delete from job_idempotency where tenant = old.id::text;
  return old;
end $$;

do $$ begin
  if to_regclass('tenant') is not null then
    execute 'create or replace trigger job_status_forget_tenant after delete on tenant for each row execute function job_status_forget_tenant()';
  end if;
end $$;
