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
  plant_id?: string;
}

export interface SyncAccepted { job_id: string; state: string }
