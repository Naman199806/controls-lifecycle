/**
 * Partner integration API shapes (Copia, SPARETECH). They mirror the pydantic models in
 * services/api/src/api/routes/partners.py. Swap for `components["schemas"][...]` from lib/api/schema.d.ts once
 * main.py registers the router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type PartnerKind = "copia" | "sparetech";
export type ConnectionStatus = "connected" | "syncing" | "ok" | "error" | "disconnected";
export type LinkStatus = "unmatched" | "proposed" | "linked" | "needs_review" | "confirmed" | "rejected";

export interface Source { label: string; url: string }

export interface PartnerInfo {
  partner: PartnerKind;
  label: string;
  reads: string;
  key_hint: string;
  sources: Source[];
  not_available: string[];
}

export interface Connection {
  id: string;
  partner: PartnerKind;
  label: string;
  account_label: string;
  status: ConnectionStatus;
  scope: Record<string, unknown>;
  /** Where the token lives. The token itself is never returned. */
  secret_source: "env" | "vault" | null;
  secret_env: string | null;
  last_sync_at: string | null;
  last_sync_started_at: string | null;
  last_error_code: string | null;
  last_error: string | null;
  counts: Record<string, number>;
  waiting_for_review: number;
  connected_at: string | null;
  updated_at: string | null;
}

export interface ConnectionPage {
  items: Connection[];
  next_cursor: string | null;
  partners: PartnerInfo[];
  vault_available: boolean;
}

export interface ConnectIn {
  partner: PartnerKind;
  api_key?: string;
  secret_env?: string;
  account_label?: string;
  org?: string;
  base_url?: string;
  environment?: "production" | "sandbox";
  field_map?: Record<string, string | null>;
  plants?: string[];
  plant_id?: string;
}

export interface PartnerLink {
  id: string;
  connection_id: string;
  partner: PartnerKind;
  object_kind: "device" | "repo" | "material";
  partner_ref: string;
  partner_name: string | null;
  machine_id: string | null;
  machine_name: string | null;
  storeroom_item_id: string | null;
  status: LinkStatus;
  match_score: number | null;
  match_reason: string | null;
  attributes: Record<string, unknown>;
  last_revision: string | null;
  last_revision_at: string | null;
  decided_at: string | null;
  label: string;
}

export interface MachineOption { id: string; name: string }

export interface LinkPage { items: PartnerLink[]; next_cursor: string | null }

export interface CopiaRevision {
  id: string;
  machine_id: string;
  revision: string;
  message: string | null;
  author: string | null;
  committed_at: string | null;
  url: string | null;
  status: "imported" | "no_program" | "parse_failed";
  detail: string | null;
  plc_version_id: string | null;
  plc_change_id: string | null;
  created_at: string;
}

export interface PartnerFact {
  link_id: string;
  storeroom_item_id: string;
  status: "linked" | "confirmed";
  manufacturer: string | null;
  part_number: string | null;
  catalog_number: string | null;
  description: string | null;
  classification: string | null;
  lifecycle: string | null;
  material_number: string | null;
  source: string;
  citation: string;
  source_url: string;
  note: string;
}

export interface SyncAccepted { job_id: string; state: string }
