/**
 * CAD part API shapes. They mirror the pydantic models in services/api/src/api/routes/cad.py. Swap these for
 * `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the router and
 * contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type TemplateKey = "sensor_bracket" | "mounting_plate" | "sensor_clamp" | "guard_panel" | "v_block";
export type FileKind = "step" | "stl" | "glb" | "pdf";
export type Scalar = number | string;
export type Params = Record<string, Scalar>;

export interface ParamSpec {
  name: string;
  label: string;
  kind: "number" | "integer" | "choice";
  default: Scalar;
  unit: "mm" | "deg" | "pcs" | "";
  min?: number | null;
  max?: number | null;
  choices: string[];
  help: string;
  step?: number | null;
}

export interface Option { key: string; label: string }
export interface MaterialOption extends Option { processes: string[] }

export interface Template {
  key: TemplateKey;
  label: string;
  summary: string;
  family: "bracket" | "plate" | "clamp" | "guard" | "nest";
  version: string;
  is_guard: boolean;
  notes: string[];
  params: ParamSpec[];
  processes: Option[];
  materials: MaterialOption[];
}

export interface Rule { id: string; title: string; source: string }

export interface TemplateList {
  items: Template[];
  checks_version: string;
  rules: Rule[];
  geometry_available: boolean;
}

export interface Check {
  rule_id: string;
  title: string;
  subject: string;
  status: "pass" | "fail";
  measured: number | null;
  required: number | null;
  unit: string;
  message: string;
  source: string;
}

export interface Dimension { label: string; text: string }

export interface CheckResult {
  template: TemplateKey;
  parameters: Params;
  checks: Check[];
  passed: boolean;
  checks_version: string;
  notes: string[];
  dimensions: Dimension[];
}

export interface ProposedValue { name: string; value: Scalar; reason: string }
export interface Dropped { name: string; reason: string }

export interface SuggestResult {
  ai_status: "ok" | "not_configured" | "failed";
  message: string | null;
  label: string;
  model: string | null;
  template: TemplateKey | null;
  template_reason: string;
  values: ProposedValue[];
  dropped: Dropped[];
  result: CheckResult | null;
}

export interface CadFile { kind: FileKind; bytes: number; media_type: string; href: string }

export interface Build {
  state: "none" | "queued" | "ready" | "failed";
  job_id: string | null;
  error_code: string | null;
  error: string | null;
  files: CadFile[];
  volume_mm3: number | null;
  bbox_mm: number[] | null;
}

export interface CadPart {
  id: string;
  title: string;
  template: TemplateKey;
  template_label: string;
  template_version: string;
  is_guard: boolean;
  parameters: Params;
  quantity: number;
  process: string;
  material: string;
  checks: Check[];
  checks_passed: boolean;
  checks_version: string;
  notes: string[];
  dimensions: Dimension[];
  status: "draft" | "approved";
  origin: "ai" | "manual";
  label: string;
  request: string | null;
  ai_reasons: Record<string, string>;
  model: string | null;
  proposal_id: string | null;
  proposal_title: string | null;
  machine_id: string | null;
  machine_name: string | null;
  machine_href: string | null;
  build: Build;
  can_approve: boolean;
  approve_blockers: string[];
  approved_by: string | null;
  approved_at: string | null;
  approval_note: string | null;
  created_at: string;
  updated_at: string;
}

export interface PartPage { items: CadPart[]; next_cursor: string | null }

export interface PartCreate {
  title: string;
  template: TemplateKey;
  parameters: Params;
  proposal_id?: string | null;
  origin?: "ai" | "manual";
  request?: string | null;
  ai_reasons?: Record<string, string>;
  model?: string | null;
}

/** 422 CAD_PARAMS_INVALID details. */
export interface ParamError { param: string; message: string }
