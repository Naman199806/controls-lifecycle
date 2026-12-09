-- 0060 Language (brief 131): a person's own language and a tenant default. Additive only.
--
--  * tenant.default_locale: the language a member sees until they choose their own ('en' | 'es'). Written with the
--    service role (admin settings), read by every member through the existing tenant_read policy (0001).
--  * user_locale: one row per member who chose a language. No row = the tenant default, which the app computes.
--    A member reads and writes their own row; owners/admins (my_admin_tenant_ids, 0037) read everyone's.
--    This is display language only: it never changes a rule, a verdict or a part number.
--
-- Read-only toward the plant: nothing here touches a PLC, MES or CMMS.

alter table tenant
  add column default_locale text not null default 'en' check (default_locale in ('en', 'es'));

create table user_locale (
  tenant_id   uuid not null,
  user_id     uuid not null,
  locale      text not null check (locale in ('en', 'es')),
  updated_at  timestamptz not null default now(),
  primary key (tenant_id, user_id),
  constraint user_locale_member_fk foreign key (tenant_id, user_id)
    references tenant_member (tenant_id, user_id) on delete cascade
);
create index user_locale_user_idx on user_locale (user_id);

alter table user_locale enable row level security;
create policy user_locale_read on user_locale for select to authenticated
  using (tenant_id in (select my_tenant_ids())
         and (user_id = auth.uid() or tenant_id in (select my_admin_tenant_ids())));
create policy user_locale_insert on user_locale for insert to authenticated
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
create policy user_locale_update on user_locale for update to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid())
  with check (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
create policy user_locale_delete on user_locale for delete to authenticated
  using (tenant_id in (select my_tenant_ids()) and user_id = auth.uid());
