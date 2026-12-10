/** Offline integrations: same shapes and rules as the API, synthetic data, never a real key. */
import { ApiError } from "../../lib/api/client";
import type { ConnectIn, Integration, IntegrationKind, IntegrationKindInfo, IntegrationPage, IntegrationTestIn, IntegrationTestOut, IntegrationTestReason } from "./types";
import { KIND_LABEL, REASON_TEXT, validateConnect } from "./logic";

export const KINDS: IntegrationKindInfo[] = [
  { kind: "maintainx", label: "MaintainX", needs_base_url: false, key_hint: "REST API key from MaintainX Settings > Organization Settings > Integrations > API Keys > + New Key (shown once)" },
  { kind: "fiix", label: "Fiix", needs_base_url: true, key_hint: "appKey:accessKey:secretKey from Fiix Settings > Connect Management > MA Connect API Application Settings > New Api Application" },
];

/** Offline "Test connection": a key containing a reason word (wrong, denied, slow, multi) shows that failure. */
const MOCK_FAILS: [string, IntegrationTestReason, number | null][] = [
  ["wrong", "wrong_key", 401], ["denied", "no_permission", 403], ["slow", "rate_limited", 429], ["multi", "needs_organization", 400],
];

const MOCK_RESOURCES: Record<IntegrationKind, IntegrationTestOut["resources"]> = {
  maintainx: [
    { resource: "locations", count: 3, complete: true, fields: ["address", "createdAt", "description", "id", "name", "parentId", "updatedAt"], found: ["id", "line name"], missing: [], missing_required: [] },
    { resource: "assets", count: 24, complete: true, fields: ["assetTypes", "createdAt", "criticalityId", "description", "extraFields", "id", "locationId", "manufacturer", "model", "name", "parentId", "serialNumber", "updatedAt"], found: ["id", "name", "location", "parent", "manufacturer", "model", "serial", "criticality", "category", "updated at"], missing: [], missing_required: [] },
    { resource: "parts", count: 40, complete: true, fields: ["barcode", "createdAt", "extraFields", "id", "name", "updatedAt", "vendors"], found: ["id", "part number"], missing: [], missing_required: [] },
    { resource: "work_orders", count: 18, complete: true, fields: ["asset", "categories", "completedAt", "createdAt", "description", "extraFields", "id", "parts", "priority", "sequentialId", "status", "title", "type", "updatedAt"], found: ["id", "opened", "closed", "asset", "parts", "type", "title", "updated at"], missing: [], missing_required: [] },
  ],
  fiix: [
    { resource: "locations", count: 2, complete: true, fields: ["bolIsSite", "id", "intKind", "intUpdated", "strCode", "strName"], found: ["id", "line name"], missing: [], missing_required: [] },
    { resource: "assets", count: 31, complete: true, fields: ["bolIsSite", "id", "intAssetLocationID", "intAssetParentID", "intCategoryID", "intKind", "intSiteID", "intUpdated", "strCode", "strCriticality", "strMake", "strModel", "strName", "strSerialNumber"], found: ["code", "name", "make", "model", "serial", "location", "parent", "category", "criticality", "kind", "updated at"], missing: [], missing_required: [] },
    { resource: "work_orders", count: 22, complete: true, fields: ["dtmDateCompleted", "dtmDateCreated", "id", "intMaintenanceTypeID", "intPriorityID", "intUpdated", "strCode", "strDescription"], found: ["code", "opened", "closed", "type", "updated at"], missing: [], missing_required: [] },
  ],
};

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
      organization_id: body.organization_id?.trim() || null,
      id: existing?.id ?? `0193c000-0000-7000-8000-0000000c${String(++db.seq).padStart(4, "0")}`,
      kind: body.kind, label: KIND_LABEL[body.kind], base_url: host,
      secret_source: mode === "paste" ? "vault" : "env", secret_env: mode === "env" ? body.secret_env!.trim() : null,
      connected_at: new Date().toISOString(), updated_at: new Date().toISOString(),
    });
    db.items = [...db.items.filter((i) => i.kind !== body.kind), next].sort((a, b) => a.kind.localeCompare(b.kind));
    return next;
  },
  test(db: MockIntegrationDb, body: IntegrationTestIn): IntegrationTestOut {
    const item = body.integration_id ? db.items.find((i) => i.id === body.integration_id) : undefined;
    if (body.integration_id && !item) throw new ApiError("NOT_FOUND", "integration not found", 404, null);
    const kind = item?.kind ?? body.kind;
    if (!kind) throw new ApiError("REQUEST_INVALID", "Say which CMMS to test (kind)", 422, null);
    const given = [body.api_key, body.secret_env, body.integration_id].filter(Boolean).length;
    if (given !== 1) throw new ApiError("REQUEST_INVALID", "Give one of: the API key, the name of a host secret, or an existing connection", 422, null);
    const checked_at = new Date().toISOString();
    const fail = (reason: IntegrationTestReason, status: number | null): IntegrationTestOut =>
      ({ kind, ok: false, mapping_ok: false, reason, message: REASON_TEXT[reason].fix[kind], status, resources: [], requests: 1, checked_at });
    if (kind === "fiix" && !item) {
      const bad = validateConnect("fiix", body.api_key ? "paste" : "env", { apiKey: body.api_key ?? "", secretEnv: body.secret_env ?? "", baseUrl: body.base_url ?? "" });
      if (bad?.includes("address")) return fail("wrong_address", null);
      if (bad?.includes("appKey")) return fail("wrong_key", null);
    }
    const key = (body.api_key ?? body.secret_env ?? "").toLowerCase();
    for (const [word, reason, status] of MOCK_FAILS) if (key.includes(word)) return fail(reason, status);
    const resources = MOCK_RESOURCES[kind].map((r) => ({ ...r, fields: [...r.fields], found: [...r.found] }));
    return { kind, ok: true, mapping_ok: true, reason: null, message: null, status: null, resources, requests: resources.length + 1, checked_at };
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
