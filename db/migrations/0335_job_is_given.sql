-- 0335 A job is given, not taken (brief 335). Additive.
--  * The permission role is read from member_profile.job, never from the persona a person chose for themselves.
--  * Two more jobs (quality, controls) and the operator role in permission overrides.
--  * Members who exist now keep exactly what they can do today: their current role is written down as a job.
--    job_before remembers a job this rewrote (Home still opens for them as before, and an admin can review).
--  * Only an owner or admin gives a job: a member writes their own profile row (0037), so a trigger holds the column.

alter table member_profile drop constraint if exists member_profile_job_check;
alter table member_profile add constraint member_profile_job_check
  check (job in ('operator', 'technician', 'supervisor', 'engineer', 'manager', 'quality', 'controls'));
alter table tenant_invite drop constraint if exists tenant_invite_job_check;
alter table tenant_invite add constraint tenant_invite_job_check
  check (job in ('operator', 'technician', 'supervisor', 'engineer', 'manager', 'quality', 'controls'));
alter table permission_override drop constraint if exists permission_override_role_check;
alter table permission_override add constraint permission_override_role_check
  check (role in ('manager', 'maintenance', 'line_owner', 'quality', 'controls', 'operator'));

alter table member_profile add column job_before text;

-- A tightening of the technician role also held for the operators who had that role until today.
insert into permission_override (tenant_id, action, role, team_id, created_by)
select o.tenant_id, o.action, 'operator', o.team_id, o.created_by
  from permission_override o
 where o.role = 'maintenance'
   and o.action in ('tickets.create', 'tickets.comment', 'tickets.assign', 'tickets.close', 'projects.post_status',
                    'line_book.edit_general', 'line_book.propose_change')
on conflict do nothing;

-- backfill: begin
-- A member with no profile row is on the default view (engineer), whose role is line owner.
insert into member_profile (tenant_id, user_id, persona)
select m.tenant_id, m.user_id, 'engineer'
  from tenant_member m
 where m.role = 'member'
   and not exists (select 1 from member_profile p where p.tenant_id = m.tenant_id and p.user_id = m.user_id);

-- Until now the persona was the role. Keep a job that already carries that role; write the matching one otherwise.
update member_profile p
   set job_before = p.job,
       job = case p.persona when 'maintenance' then 'technician' else p.persona end
  from tenant_member m
 where m.tenant_id = p.tenant_id and m.user_id = p.user_id and m.role = 'member'
   and coalesce(p.job, '') <> case p.persona when 'maintenance' then 'technician' else p.persona end
   and not (p.persona = 'engineer' and coalesce(p.job, '') = 'supervisor');
-- backfill: end

create or replace function member_profile_job_guard() returns trigger
language plpgsql set search_path = public as $$
begin
  if current_user = 'authenticated' and new.job is not null
     and (tg_op = 'INSERT' or new.job is distinct from old.job)
     and new.tenant_id not in (select my_admin_tenant_ids()) then
    raise exception 'only an owner or admin gives a job' using errcode = '42501';
  end if;
  return new;
end $$;
create trigger member_profile_job_guard before insert or update on member_profile
  for each row execute function member_profile_job_guard();
