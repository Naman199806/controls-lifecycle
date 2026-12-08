/**
 * Sourcing API shapes. They mirror the pydantic models in services/api/src/api/routes/sourcing.py and
 * packages/rules/src/rules/sourcing.py. Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type Condition = "new" | "surplus" | "refurbished" | "used";
export type SupplierKind = "authorized" | "refurbisher" | "surplus" | "other";
export type RfqStatus = "draft" | "sent" | "quoting" | "decided" | "cancelled";
export type QuoteStatus = "extracted" | "confirmed" | "withdrawn";
export type DecisionStatus = "on_order" | "received" | "cancelled";
export type Channel = "email" | "copy" | "phone" | "portal";
export type Severity = "block" | "warn" | "info";
export type RfqSource = "spares" | "lifecycle" | "device" | "selection" | "troubleshoot" | "retrofit" | "cad"
  | "proposal" | "manual" | "work_order" | "other";

export interface Supplier {
  id: string;
  name: string;
  kind: SupplierKind;
  authorized_for: string[];
  conditions: Condition[];
  email: string | null;
  phone: string | null;
  contact_name: string | null;
  notes: string | null;
  active: boolean;
}
export type SupplierIn = Omit<Supplier, "id" | "active"> & { active?: boolean | null };

export interface Flag { code: string; severity: Severity; message: string; source: string }

export interface QuoteResult {
  quote_id: string;
  supplier_id: string;
  supplier_name: string;
  authorized: boolean;
  acceptable: boolean;
  flags: Flag[];
  condition: Condition | null;
  unit_price: string | null;
  currency: string | null;
  total_price: string | null;
  lead_time_days: number | null;
  arrives_on: string | null;
  meets_need_by: boolean | null;
  warranty_months: number | null;
}

export interface Requirement {
  catalog_number: string;
  manufacturer: string | null;
  quantity: number;
  need_by: string | null;
  conditions_allowed: Condition[];
  safety_part: boolean;
  currency: string;
}

export interface Comparison {
  requirement: Requirement;
  quotes: QuoteResult[];
  cheapest_acceptable: string | null;
  fastest_acceptable: string | null;
  notes: string[];
  policy_version: string;
  notice: string;
}

export interface CitedField { value: unknown; quote: string }

export interface QuoteFields {
  catalog_number: string | null;
  condition: Condition | null;
  unit_price: string | null;
  currency: string | null;
  quantity_available: number | null;
  lead_time_days: number | null;
  warranty_months: number | null;
  traceable: boolean | null;
  valid_until: string | null;
}

export interface Quote extends QuoteFields {
  id: string;
  rfq_line_id: string;
  supplier_id: string;
  supplier_name: string;
  status: QuoteStatus;
  cited: Record<string, CitedField>;
  ai_label: string | null;
  source_text: string | null;
  confirmed_at: string | null;
}

export interface Decision {
  id: string;
  rfq_line_id: string;
  quote_id: string;
  reason: string;
  status: DecisionStatus;
  expected_on: string | null;
  work_order_id: string | null;
  work_order_ref: string | null;
  proposal_id: string | null;
  decided_by: string | null;
  decided_at: string;
  status_reason: string | null;
  policy_version: string;
}

export interface RfqLine {
  id: string;
  catalog_number: string;
  manufacturer: string | null;
  description: string | null;
  quantity: number;
  need_by: string | null;
  conditions_allowed: Condition[];
  safety_part: boolean;
  device_id: string | null;
  quotes: Quote[];
  comparison: Comparison;
  decision: Decision | null;
}

export interface Recipient {
  supplier_id: string;
  supplier_name: string;
  supplier_email: string | null;
  sent_at: string | null;
  channel: Channel | null;
}

export interface RfqSummary {
  id: string;
  ref: string;
  line_id: string;
  line_name: string | null;
  machine_id: string | null;
  machine_name: string | null;
  title: string;
  status: RfqStatus;
  currency: string;
  source: RfqSource | null;
  source_ref: string | null;
  created_at: string;
  updated_at: string;
}

export interface Rfq extends RfqSummary {
  note: string | null;
  lines: RfqLine[];
  recipients: Recipient[];
  notice: string;
}

export interface RfqMessage {
  supplier_id: string;
  supplier_name: string;
  to: string | null;
  subject: string;
  body: string;
  mailto: string | null;
  sent_at: string | null;
}

export interface OnOrderItem {
  catalog_number: string;
  quantity: number;
  condition: Condition | null;
  supplier_name: string;
  expected_on: string | null;
  decided_at: string;
  decision_id: string;
  rfq_id: string;
  rfq_title: string;
  line_id: string;
  href: string;
  label: string;
}

export interface OnOrderPart { catalog_number: string; quantity: number; items: OnOrderItem[] }

export interface LineSourcing {
  line_id: string;
  line_name: string;
  items: RfqSummary[];
  next_cursor: string | null;
  counts: Record<RfqStatus, number>;
  on_order: OnOrderItem[];
  notice: string;
}

export interface LineRollup { line_id: string; line_name: string; counts: Record<RfqStatus, number>; on_order: number; href: string }
export interface PlantSourcing { plant_id: string; lines: LineRollup[]; totals: Record<string, number> }

export interface RuleInfo { code: string; severity: string; description: string; source: string }
export interface Policy { version: string; conditions: Condition[]; supplier_kinds: SupplierKind[]; rules: RuleInfo[]; notice: string }

export interface ExtractResult {
  ai_status: "ok" | "not_configured" | "failed" | "no_evidence";
  message: string | null;
  model: string | null;
  label: string;
  truncated: boolean;
  quotes: Quote[];
  unmatched: number;
  dropped: Array<{ field: string; value: string; reason: string }>;
}

export interface RfqLineIn {
  catalog_number: string;
  quantity: number;
  need_by: string | null;
  conditions_allowed: Condition[];
  safety_part: boolean;
  manufacturer: string | null;
  description: string | null;
  device_id: string | null;
}

export interface RfqCreate {
  line_id: string;
  machine_id: string | null;
  title: string | null;
  currency: string;
  note: string | null;
  source: RfqSource | null;
  source_ref: string | null;
  lines: RfqLineIn[];
  supplier_ids: string[];
}

export interface DecisionIn {
  rfq_line_id: string;
  quote_id: string;
  reason: string;
  expected_on?: string | null;
  work_order_ref?: string | null;
  work_order_id?: string | null;
  proposal_id?: string | null;
}
