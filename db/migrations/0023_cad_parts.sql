-- 0023 Fixture and bracket generator (brief 83). Additive only.
--
--  * cad_part: one simple part made from a parametric template (sensor bracket, mounting plate, clamp block,
--    guard panel, V-nest): the template and its version, the parameters (JSON, mm), the DFM checks computed
--    from them by fixed rules (JSON, with the checks version), refs to the generated files in object storage
--    (STEP, STL, GLB, PDF drawing) and who approved it. Status draft -> approved. An AI may have proposed the
--    parameter values (origin 'ai', reasons kept); a person edits them, the rules decide whether it can be
--    approved: approval needs every check passed and files built from the current parameters.
-- Nothing here is written to a PLC, MES or CMMS, and nothing marks a part safety-rated or a guard compliant.

create table cad_part (
  id                 uuid primary key,                            -- UUIDv7 from the app
  tenant_id          uuid not null references tenant(id) on delete cascade,
  proposal_id        uuid,                                        -- the improvement proposal it came from
  machine_id         uuid references machine(id) on delete set null,
  title              text not null check (length(title) between 1 and 200),
  template           text not null check (template in
                       ('sensor_bracket', 'mounting_plate', 'sensor_clamp', 'guard_panel', 'v_block')),
  template_version   text not null check (length(template_version) between 1 and 20),
  parameters         jsonb not null,                              -- validated template parameters (mm)
  quantity           integer not null default 1 check (quantity between 1 and 1000),
  process            text not null check (length(process) between 1 and 40),
  material           text not null check (length(material) between 1 and 40),
  checks             jsonb not null default '[]'::jsonb,          -- [cad.dfm.Check]
  checks_version     text not null check (length(checks_version) between 1 and 40),
  checks_passed      boolean not null,
  status             text not null default 'draft' check (status in ('draft', 'approved')),
  origin             text not null default 'manual' check (origin in ('ai', 'manual')),
  request            text check (length(request) <= 2000),        -- what the person asked for
  ai_reasons         jsonb not null default '{}'::jsonb,          -- {param: reason} from the AI suggestion
  model              text check (length(model) <= 200),
  build_state        text not null default 'none' check (build_state in ('none', 'queued', 'ready', 'failed')),
  build_job_id       text check (length(build_job_id) <= 100),
  build_error_code   text check (length(build_error_code) <= 100),
  build_error        text check (length(build_error) <= 1000),
  built_params_hash  text check (length(built_params_hash) <= 80),
  files              jsonb not null default '{}'::jsonb,          -- {step|stl|glb|pdf: {ref, bytes, sha256}}
  build_info         jsonb not null default '{}'::jsonb,          -- {volume_mm3, bbox_mm}
  approved_by        uuid references auth.users(id) on delete set null,
  approved_at        timestamptz,
  approval_note      text check (length(approval_note) <= 1000),
  created_by         uuid references auth.users(id) on delete set null,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  constraint cad_part_parameters_object check (jsonb_typeof(parameters) = 'object'),
  constraint cad_part_checks_array check (jsonb_typeof(checks) = 'array'),
  constraint cad_part_files_object check (jsonb_typeof(files) = 'object'),
  constraint cad_part_ai_reasons_object check (jsonb_typeof(ai_reasons) = 'object'),
  -- the database refuses an approval the rules would not give
  constraint cad_part_approval_needs_checks_and_files check (
    status = 'draft' or (checks_passed and build_state = 'ready' and approved_at is not null)),
  -- FK checks bypass RLS: pairing tenant_id with the parent stops a part pointing at another tenant's proposal
  foreign key (tenant_id, proposal_id) references improvement_proposal (tenant_id, id) on delete set null (proposal_id)
);
create index cad_part_tenant_idx on cad_part (tenant_id, id);
create index cad_part_proposal_idx on cad_part (tenant_id, proposal_id);
create index cad_part_machine_idx on cad_part (machine_id);
create index cad_part_created_by_idx on cad_part (created_by);
create index cad_part_approved_by_idx on cad_part (approved_by);

alter table cad_part enable row level security;
create policy tenant_isolation on cad_part for all to authenticated
  using (tenant_id in (select my_tenant_ids()))
  with check (tenant_id in (select my_tenant_ids()));
