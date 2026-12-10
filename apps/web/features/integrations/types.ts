/**
 * CMMS integration API shapes. They mirror the pydantic models in services/api/src/api/routes/integrations.py.
 * Swap these for `components["schemas"][...]` from lib/api/schema.d.ts once main.py registers the
 * router and contracts/openapi.json is regenerated (see the PR's integration notes).
 */
export type IntegrationKind = "maintainx" | "fiix";
export type IntegrationStatus = "connected" | "syncing" | "ok" | "error" | "disconnected";

export interface IntegrationKindInfo {
  kind: IntegrationKind;
  label: string;
  needs_base_url: boolean;
  key_hint: string;
}

export interface Integration {
  id: string;
  kind: IntegrationKind;
  label: string;
  status: IntegrationStatus;
  base_url: string | null;
  organization_id?: string | null;
  plant_id: string | null;
  /** Where the key lives. The key itself is never returned by the API. */
  secret_source: "env" | "vault" | null;
  secret_env: string | null;
  last_sync_at: string | null;
  last_sync_started_at: string | null;
  last_error_code: string | null;
  last_error: string | null;
  counts: Record<string, number>;
  synced_until: string | null;
  last_asset_import_id: string | null;
  last_work_order_import_id: string | null;
  connected_at: string | null;
  updated_at: string | null;
}

export interface IntegrationPage {
  items: Integration[];
  next_cursor: string | null;
  kinds: IntegrationKindInfo[];
  vault_available: boolean;
}

export interface ConnectIn {
  kind: IntegrationKind;
  api_key?: string;
  secret_env?: string;
  base_url?: string;
  organization_id?: string;
  plant_id?: string;
}

/** Test a connection (POST /integrations/test): one of api_key, secret_env or integration_id. */
export interface IntegrationTestIn {
  kind?: IntegrationKind;
  api_key?: string;
  secret_env?: string;
  integration_id?: string;
  base_url?: string;
  organization_id?: string;
}

export type IntegrationTestReason =
  | "wrong_key" | "no_permission" | "rate_limited" | "wrong_address" | "needs_organization"
  | "unavailable" | "unexpected_response" | "refused" | "too_large";

export interface IntegrationTestResource {
  resource: string;
  count: number;
  complete: boolean;
  /** Field names of the first record; never values. */
  fields: string[];
  found: string[];
  missing: string[];
  missing_required: string[];
}

export interface IntegrationTestOut {
  kind: IntegrationKind;
  ok: boolean;
  mapping_ok: boolean;
  reason: IntegrationTestReason | null;
  message: string | null;
  status: number | null;
  resources: IntegrationTestResource[];
  requests: number;
  checked_at: string;
}

export interface SyncAccepted { job_id: string; state: string }
