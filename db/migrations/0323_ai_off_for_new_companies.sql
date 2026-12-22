-- 0323 A new company starts with AI off (brief 323). Additive only.
--
--  * Companies that exist when this runs keep their setting. Until now "no row" meant on, so each one without a row
--    gets an explicit ai_off = false.
--  * From here on every new tenant gets an ai_off = true row, however it is created. An owner or admin turns it on
--    (guided setup, or Settings > Security). The sample sandbox and the demo company turn it on themselves.
-- Read-only toward plant systems.

insert into tenant_ai_setting (tenant_id, ai_off)
select id, false from tenant
on conflict (tenant_id) do nothing;

-- security definer: whoever may create a company needs no write access to the settings table.
create function tenant_starts_with_ai_off() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  insert into public.tenant_ai_setting (tenant_id, ai_off) values (new.id, true) on conflict (tenant_id) do nothing;
  return new;
end $$;

do $$
declare r text;
begin
  revoke all on function public.tenant_starts_with_ai_off() from public;
  foreach r in array array['anon', 'authenticated', 'service_role'] loop
    if exists (select 1 from pg_roles where rolname = r) then
      execute format('revoke all on function public.tenant_starts_with_ai_off() from %I', r);
    end if;
  end loop;
end $$;

create trigger tenant_ai_off_by_default after insert on tenant
  for each row execute function tenant_starts_with_ai_off();
