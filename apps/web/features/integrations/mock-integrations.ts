/** Offline integrations: same shapes and rules as the API, synthetic data, never a real key. */
import { ApiError } from "../../lib/api/client";
import type { ConnectIn, Integration, IntegrationKindInfo, IntegrationPage } from "./types";
import { KIND_LABEL, validateConnect } from "./logic";

export const KINDS: IntegrationKindInfo[] = [
  { kind: "maintainx", label: "MaintainX", needs_base_url: false, key_hint: "API key from MaintainX Settings > Integrations > API keys (read access is enough)" },
  { kind: "fiix", label: "Fiix", needs_base_url: true, key_hint: "appKey:accessKey:secretKey from Fiix Settings > API applications" },
];

export type MockIntegrationDb = { items: Integration[]; seq: number; vault: boolean };

const base = (over: Partial<Integration>): Integration => ({
  id: "", kind: "maintainx", label: "MaintainX", status: "connected", base_url: null, plant_id: null,
  secret_source: "vault", secret_env: null, last_sync_at: null, last_sync_started_at: null, last_error_code: null,
  last_error: null, counts: {}, synced_until: null, last_asset_import_id: null, last_work_order_import_id: null,
  connected_at: "2026-11-02T09:00:00Z", updated_at: "2026-12-07T05:02:00Z", ...over,
});

export function seedIntegrations(now = Date.now()): MockIntegrationDb {
  const ago = (m: number) => new Date(now - m * 60000).toISOString();
  return {
    seq: 1, vault: true,
    items: [base({
      id: "0193c000-0000-7000-8000-0000000c0001", status: "ok", last_sync_at: ago(185), last_sync_started_at: ago(186),
      synced_until: "2026-12-07T01:12:00+00:00", last_asset_import_id: "0193c000-0000-7000-8000-0000000a0001",
      counts: { assets_read: 412, assets_imported: 9, assets_rejected: 1, machines_created: 2, machines_updated: 7, needs_review: 3,
        work_orders_read: 57, work_orders_imported: 56, work_orders_rejected: 1, work_orders_matched: 49, parts_read: 1310, locations_read: 14, requests: 23 },
    })],
  };
}

export const mockIntegrations = {
  page: (db: MockIntegrationDb): IntegrationPage => ({ items: db.items.map((i) => ({ ...i, counts: { ...i.counts } })), next_cursor: null, kinds: KINDS, vault_available: db.vault }),
  connect(db: MockIntegrationDb, body: ConnectIn): Integration {
    const mode = body.api_key ? "paste" : "env";
    const bad = validateConnect(body.kind, mode, { apiKey: body.api_key ?? "", secretEnv: body.secret_env ?? "", baseUrl: body.base_url ?? "" });
    if (bad) throw new ApiError("REQUEST_INVALID", bad, 422, null);
    if (mode === "paste" && !db.vault) throw new ApiError("STORE_INVALID_INPUT", "Supabase Vault is not available here; set the key as a host secret (an environment variable named CMMS_...) and connect with its name", 422, null);
    const existing = db.items.find((i) => i.kind === body.kind);
    const host = body.base_url ? `https://${body.base_url.replace(/^https:\/\//i, "").replace(/\/(api\/?)?$/i, "").toLowerCase()}` : null;
    const next = base({
      id: existing?.id ?? `0193c000-0000-7000-8000-0000000c${String(++db.seq).padStart(4, "0")}`,
      kind: body.kind, label: KIND_LABEL[body.kind], base_url: host,
      secret_source: mode === "paste" ? "vault" : "env", secret_env: mode === "env" ? body.secret_env!.trim() : null,
      connected_at: new Date().toISOString(), updated_at: new Date().toISOString(),
    });
    db.items = [...db.items.filter((i) => i.kind !== body.kind), next].sort((a, b) => a.kind.localeCompare(b.kind));
    return next;
  },
  sync(db: MockIntegrationDb, id: string): { job_id: string; state: string } {
    const i = db.items.find((x) => x.id === id);
    if (!i) throw new ApiError("NOT_FOUND", "integration not found", 404, null);
    if (i.status === "disconnected") throw new ApiError("CONFLICT", "This integration is disconnected; connect it again first", 409, null);
    const now = new Date().toISOString();
    Object.assign(i, {
      status: "ok", last_sync_started_at: now, last_sync_at: now, last_error: null, last_error_code: null, synced_until: now,
      counts: i.counts.assets_read ? { ...i.counts, machines_created: 0, work_orders_imported: 3, work_orders_matched: 3, work_orders_read: 3, assets_imported: 0, needs_review: 0, assets_rejected: 0, work_orders_rejected: 0 }
        : { assets_read: 128, assets_imported: 128, machines_created: 126, machines_updated: 2, needs_review: 11, assets_rejected: 0, work_orders_read: 340, work_orders_imported: 338, work_orders_rejected: 2, work_orders_matched: 301, parts_read: 512, locations_read: 6, requests: 12 },
    });
    return { job_id: `mock-sync-${id.slice(-4)}`, state: "succeeded" };
  },
  disconnect(db: MockIntegrationDb, id: string): Integration {
    const i = db.items.find((x) => x.id === id);
    if (!i) throw new ApiError("NOT_FOUND", "integration not found", 404, null);
    Object.assign(i, { status: "disconnected", secret_source: null, secret_env: null, updated_at: new Date().toISOString() });
    return { ...i };
  },
};
