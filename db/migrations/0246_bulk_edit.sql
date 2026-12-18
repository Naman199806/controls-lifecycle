-- 0246 Bulk without pain (brief 261). Additive only.
--
--  * ticket_batch.action also allows 'priority': the ticket bulk bar (0237) gains a priority change. The old check is
--    replaced by a wider one; every row already stored still passes.
--  * pm_task.owner_user_id / owner_name: who looks after a PM task. Null = nobody named yet. Changed by people in this
--    app only; the CMMS is never written.
--  * bulk_batch: one bulk edit of PM tasks or machines and what each row looked like before and after, so one Undo can
--    put it back (once, and only rows nobody changed since). Only the person who made it reads or undoes it.
-- Tenant RLS on the new table. Read-only toward the plant: nothing here writes to a PLC, MES or CMMS.

alter table ticket_batch drop constraint if exists ticket_batch_action_check;
alter table ticket_batch add constraint ticket_batch_action_check
  check (action in ('assign', 'label', 'due', 'project', 'status', 'priority'));

alter table pm_task add column if not exists owner_user_id uuid references auth.users(id) on delete set null;
alter table pm_task add column if not exists owner_name text check (owner_name is null or char_length(owner_name) between 1 and 120);

create table bulk_batch (
  id          uuid primary key,
  tenant_id   uuid not null references tenant(id) on delete cascade,
  user_id     uuid not null references auth.users(id) on delete cascade,
  entity      text not null check (entity in ('pm_task', 'machine')),
  items       jsonb not null,           -- [{id, before, after}]
  created_at  timestamptz not null default now(),
  undone_at   timestamptz
);
create index bulk_batch_user_idx on bulk_batch (tenant_id, user_id, created_at desc);
create index bulk_batch_user_fk_idx on bulk_batch (user_id);

alter table bulk_batch enable row level security;
create policy own_row on bulk_batch for all to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
