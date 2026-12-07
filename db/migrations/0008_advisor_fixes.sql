-- Fixes from the Supabase security and performance advisors (first staging deploy, 2026-12-07).
-- Safe on plain Postgres too (test containers): Supabase-only objects are guarded.

-- 1. my_tenant_ids() is SECURITY DEFINER and was callable by anyone via /rest/v1/rpc.
--    Only signed-in users need it (RLS policies run as `authenticated`).
revoke execute on function my_tenant_ids() from public;
do $$ begin
  if exists (select 1 from pg_roles where rolname = 'anon') then
    execute 'revoke execute on function my_tenant_ids() from anon';
  end if;
  if exists (select 1 from pg_roles where rolname = 'authenticated') then
    execute 'grant execute on function my_tenant_ids() to authenticated';
  end if;
end $$;

-- 2. Keep extensions out of the exposed public schema (Supabase provides `extensions`,
--    which is on the search_path, so vector(1536) columns keep working).
do $$ begin
  if exists (select 1 from pg_namespace where nspname = 'extensions')
     and exists (select 1 from pg_extension e join pg_namespace n on n.oid = e.extnamespace
                 where e.extname = 'vector' and n.nspname = 'public') then
    execute 'alter extension vector set schema extensions';
  end if;
end $$;

-- 3. Index every foreign key (tenant_id indexes also speed up every RLS-filtered query).
create index if not exists api_key_created_by_idx            on api_key (created_by);
create index if not exists audit_log_tenant_idx              on audit_log (tenant_id, at desc);
create index if not exists audit_log_user_idx                on audit_log (user_id);
create index if not exists device_tenant_idx                 on device (tenant_id);
create index if not exists document_uploaded_by_idx          on document (uploaded_by);
create index if not exists extraction_reviewed_by_idx        on extraction (reviewed_by);
create index if not exists line_plant_idx                    on line (plant_id);
create index if not exists line_tenant_idx                   on line (tenant_id);
create index if not exists panel_tenant_idx                  on panel (tenant_id);
create index if not exists plant_tenant_idx                  on plant (tenant_id);
create index if not exists risk_score_machine_idx            on risk_score (machine_id, computed_at desc);
create index if not exists risk_score_tenant_idx             on risk_score (tenant_id);
create index if not exists storeroom_plant_idx               on storeroom (plant_id);
create index if not exists storeroom_item_catalog_part_idx   on storeroom_item (catalog_part_id);
create index if not exists storeroom_item_source_doc_idx     on storeroom_item (source_document_id);
create index if not exists storeroom_item_tenant_idx         on storeroom_item (tenant_id);
create index if not exists successor_link_to_part_idx        on successor_link (to_part_id);
create index if not exists swap_record_from_part_idx         on swap_record (from_part_id);
create index if not exists swap_record_to_part_idx           on swap_record (to_part_id);
create index if not exists tenant_invite_accepted_by_idx     on tenant_invite (accepted_by);
create index if not exists tenant_invite_invited_by_idx      on tenant_invite (invited_by);
create index if not exists tenant_member_user_idx            on tenant_member (user_id);
create index if not exists work_order_machine_idx            on work_order (machine_id);
create index if not exists work_order_tenant_idx             on work_order (tenant_id);

-- swap_record keeps RLS on with no policy on purpose: only the service role may read it.
