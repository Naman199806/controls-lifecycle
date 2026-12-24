-- 0330 People have names and jobs (brief 330). Additive.
--  * A job (operator, technician, supervisor, engineer, manager) and a line travel with an invite and are applied
--    when it is accepted. The job is kept on member_profile; it shapes Home and the line roles, never RLS.
--  * tenant_member.display_name: the name a person gave when joining.
--  * tenant_invite.revoked_at: a revoked or replaced link stops working.
--  * member_contacts(): names and emails of one company. service_role cannot read auth.users, so this runs as the
--    migration owner; only service_role may call it, and store.tenants decides who sees what.

alter table tenant_member add column display_name text check (char_length(display_name) between 1 and 120);

alter table tenant_invite
  add column job        text check (job in ('operator', 'technician', 'supervisor', 'engineer', 'manager')),
  add column line_id    uuid references line(id) on delete set null,
  add column revoked_at timestamptz;
create index tenant_invite_line_idx on tenant_invite (line_id);

alter table member_profile
  add column job text check (job in ('operator', 'technician', 'supervisor', 'engineer', 'manager'));

-- to_jsonb(u) reads the sign-in columns when they exist (they do on Supabase) and gives null when they do not.
create or replace function member_contacts(p_tenant uuid)
returns table (user_id uuid, role text, name text, email text)
language sql stable security definer set search_path = ''
as $$
  select m.user_id, m.role::text,
         coalesce(nullif(btrim(m.display_name), ''),
                  nullif(btrim(to_jsonb(u) -> 'raw_user_meta_data' ->> 'full_name'), ''),
                  nullif(btrim(to_jsonb(u) -> 'raw_user_meta_data' ->> 'name'), ''),
                  (select o.name from public.org_person o where o.tenant_id = m.tenant_id and o.id = m.user_id)),
         coalesce(nullif(to_jsonb(u) ->> 'email', ''),
                  (select i.email from public.tenant_invite i where i.tenant_id = m.tenant_id
                     and i.accepted_by = m.user_id order by i.accepted_at desc limit 1),
                  (select o.email from public.org_person o where o.tenant_id = m.tenant_id and o.id = m.user_id))
    from public.tenant_member m
    left join auth.users u on u.id = m.user_id
   where m.tenant_id = p_tenant
$$;
revoke all on function member_contacts(uuid) from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke all on function member_contacts(uuid) from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'revoke all on function member_contacts(uuid) from authenticated';
  end if;
  if exists (select 1 from pg_roles where rolname = 'service_role') then
    execute 'grant execute on function member_contacts(uuid) to service_role';
  end if;
end $$;
