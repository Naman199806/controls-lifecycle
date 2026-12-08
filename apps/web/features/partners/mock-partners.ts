/** Offline partner integrations: same shapes and rules as the API, synthetic data, never a real token. */
import { ApiError } from "../../lib/api/client";
import { catalogKey } from "../parts/logic";
import { validateConnect, type ConnectForm } from "./logic";
import type { Connection, ConnectionPage, ConnectIn, CopiaRevision, LinkPage, MachineOption, PartnerFact, PartnerInfo, PartnerLink } from "./types";

export const MACHINES: MachineOption[] = [
  { id: "m-capper-2", name: "Capper 2" }, { id: "m-filler-3", name: "Filler 3" }, { id: "m-labeler-1", name: "Labeler 1" },
  { id: "m-palletizer", name: "Palletizer" },
];

export const PARTNERS: PartnerInfo[] = [
  {
    partner: "copia", label: "Copia",
    reads: "Repositories, DeviceLink devices and their backups (program files, commit message, author)",
    key_hint: "A Copia personal access or application token with repository, site, project and job read",
    sources: [{ label: "Copia API 1.9.0 (OpenAPI)", url: "https://app.copia.io/public/api/spec.json" },
      { label: "Copia API overview", url: "https://docs.copia.io/docs/devicelink/additional-features/copia-api" }],
    not_available: ["Webhooks we can receive: Copia's API creates Azure DevOps webhooks only, and the generic webhook's payload is not documented, so we sync on a schedule",
      "File download for a source-control commit: map the DeviceLink device to get program files"],
  },
  {
    partner: "sparetech", label: "SPARETECH",
    reads: "Cleaned material data from creation, change and extension intents (never confirmed or rejected by us)",
    key_hint: "client_id:client_secret from SPARETECH (one token is requested per sync)",
    sources: [{ label: "SPARETECH Sync API 0.2.0", url: "https://docs.sparetech.io/v1/" }],
    not_available: ["Reading the full material master: the Sync API documents no read endpoint for it, so records come from intents",
      "A lifecycle / obsolescence or classification field: map one only if your export mapping carries it", "Storerooms and webhooks"],
  },
];

export type MockPartnerDb = { items: Connection[]; links: PartnerLink[]; revisions: CopiaRevision[]; facts: PartnerFact[]; seq: number; vault: boolean };

const COPIA_ID = "0193c000-0000-7000-8000-00000000c011";
const ST_ID = "0193c000-0000-7000-8000-00000000c012";
export const MOCK_VERSION_ID = "0193c000-0000-7000-8000-0000000097a2";
export const MOCK_ITEM_ID = "0193c000-0000-7000-8000-00000000f501";

const conn = (over: Partial<Connection>): Connection => ({
  id: "", partner: "copia", label: "Copia", account_label: "", status: "connected", scope: {}, secret_source: "vault",
  secret_env: null, last_sync_at: null, last_sync_started_at: null, last_error_code: null, last_error: null, counts: {},
  waiting_for_review: 0, connected_at: "2026-12-01T09:00:00Z", updated_at: "2026-12-08T05:02:00Z", ...over,
});

const link = (over: Partial<PartnerLink>): PartnerLink => ({
  id: "", connection_id: COPIA_ID, partner: "copia", object_kind: "device", partner_ref: "", partner_name: null, machine_id: null, machine_name: null,
  storeroom_item_id: null, status: "unmatched", match_score: null, match_reason: null, attributes: {}, last_revision: null,
  last_revision_at: null, decided_at: null, label: "", ...over,
});

export function seedPartners(now = Date.now()): MockPartnerDb {
  const ago = (m: number) => new Date(now - m * 60000).toISOString();
  const db: MockPartnerDb = {
    seq: 20, vault: true,
    items: [
      conn({ id: COPIA_ID, account_label: "acme-foods", status: "ok", scope: { org: "acme-foods", base_url: "https://app.copia.io" },
        last_sync_at: ago(42), last_sync_started_at: ago(43), waiting_for_review: 2,
        counts: { objects: 14, proposed: 2, linked_objects: 6, revisions: 3, versions: 2, changes: 2, no_program: 1, parse_failed: 0, requests: 31 } }),
      conn({ id: ST_ID, partner: "sparetech", label: "SPARETECH", account_label: "SPARETECH production", status: "ok",
        scope: { environment: "production", field_map: { manufacturer: "MANU", part_number: "ART_NUM", description: "DESC", classification: "ECLASS", lifecycle: "LIFECYCLE" }, plants: ["1000"] },
        last_sync_at: ago(180), last_sync_started_at: ago(181), waiting_for_review: 1,
        counts: { records: 1842, linked: 611, needs_review: 1, back_to_review: 0, unmatched_records: 1230, skipped: 4, requests: 22 } }),
    ],
    links: [
      link({ id: "l1", partner_ref: "device:North/501", partner_name: "Filler 3 PLC", machine_id: "m-filler-3", machine_name: "Filler 3", status: "proposed", match_score: 0.8,
        match_reason: "one name contains the other", attributes: { type: "rockwell_plc", site: "North", project: "Filler 3" } }),
      link({ id: "l2", object_kind: "repo", partner_ref: "repo:capper-2", partner_name: "capper-2", machine_id: "m-capper-2", machine_name: "Capper 2", status: "proposed", match_score: 1,
        match_reason: "same name", attributes: { repo: "capper-2" } }),
      link({ id: "l3", partner_ref: "device:North/502", partner_name: "Palletizer HMI", status: "unmatched", attributes: { type: "rockwell_panel_view_me_hmi", site: "North" } }),
      link({ id: "l4", partner_ref: "device:North/503", partner_name: "Labeler 1", machine_id: "m-labeler-1", machine_name: "Labeler 1", status: "confirmed", last_revision: "3f2a9c1e5b7d4a6f8e0c", last_revision_at: ago(600), decided_at: ago(5000) }),
      link({ id: "l5", connection_id: ST_ID, partner: "sparetech", object_kind: "material", partner_ref: "1756-EN2T|allenbradley", partner_name: "EtherNet/IP module",
        storeroom_item_id: "0193c000-0000-7000-8000-00000000f502", status: "needs_review",
        match_reason: "manufacturer differs: ours 'Rockwell Automation', SPARETECH 'Allen-Bradley'",
        attributes: { manufacturer: "Allen-Bradley", part_number: "1756-EN2T", catalog_number: "1756-EN2T", citation: "SPARETECH Sync API, extension intent 904137 (2026-12-02)" } }),
    ],
    revisions: [
      { id: "r1", machine_id: "m-labeler-1", revision: "3f2a9c1e5b7d4a6f8e0c", message: "Raise jam timer to 4 s after Tuesday's stops", author: "Dana Ortiz",
        committed_at: ago(600), url: "https://app.copia.io/acme-foods/labeler-1/commit/3f2a9c1e5b7d4a6f8e0c", status: "imported", detail: null,
        plc_version_id: MOCK_VERSION_ID, plc_change_id: "0193c000-0000-7000-8000-0000000097c1", created_at: ago(40) },
    ],
    facts: [
      { link_id: "f1", storeroom_item_id: MOCK_ITEM_ID, status: "linked", manufacturer: "Siemens", part_number: "6ES7214-1AG40-0XB0",
        catalog_number: "6ES7214-1AG40-0XB0", description: "SIMATIC S7-1200 CPU 1214C DC/DC/DC", classification: "27-24-22-07",
        lifecycle: "Phase-out announced", material_number: "79850030905", source: "SPARETECH",
        citation: "SPARETECH Sync API, change intent 904136 (2026-12-04)", source_url: "https://docs.sparetech.io/v1/",
        note: "Source: SPARETECH. Shown for reference; our own rules decide lifecycle and compatibility." },
    ],
  };
  for (const l of db.links) l.label = l.status;
  return db;
}

const pageOf = (db: MockPartnerDb): ConnectionPage => ({
  items: db.items.map((c) => ({ ...c, counts: { ...c.counts }, waiting_for_review: db.links.filter((l) => l.connection_id === c.id && (l.status === "proposed" || l.status === "needs_review")).length })),
  next_cursor: null, partners: PARTNERS, vault_available: db.vault,
});

function find<T extends { id: string }>(xs: T[], id: string, what: string): T {
  const x = xs.find((i) => i.id === id);
  if (!x) throw new ApiError("NOT_FOUND", `${what} not found`, 404, null);
  return x;
}

export const mockPartners = {
  page: pageOf,
  connect(db: MockPartnerDb, body: ConnectIn): Connection {
    const mode = body.api_key ? "paste" : "env";
    const form: ConnectForm = { token: body.api_key ?? "", secretEnv: body.secret_env ?? "", org: body.org ?? "", baseUrl: body.base_url ?? "",
      environment: body.environment ?? "production", lifecycleField: "", classificationField: "", plants: "" };
    const bad = validateConnect(body.partner, mode, form);
    if (bad) throw new ApiError("REQUEST_INVALID", bad, 422, null);
    if (mode === "paste" && !db.vault) throw new ApiError("STORE_INVALID_INPUT", "Supabase Vault is not available here; set the token as a host secret (an environment variable named PARTNER_...) and connect with its name", 422, null);
    const existing = db.items.find((i) => i.partner === body.partner);
    const scope = body.partner === "copia"
      ? { org: body.org, base_url: body.base_url ? `https://${body.base_url.replace(/^https:\/\//i, "").replace(/\/$/, "").toLowerCase()}` : "https://app.copia.io" }
      : { environment: body.environment ?? "production", field_map: { manufacturer: "MANU", part_number: "ART_NUM", description: "DESC", classification: null, lifecycle: null, ...body.field_map }, plants: body.plants ?? [] };
    const next = conn({
      id: existing?.id ?? `0193c000-0000-7000-8000-0000000c${String(++db.seq).padStart(4, "0")}`, partner: body.partner,
      label: body.partner === "copia" ? "Copia" : "SPARETECH", account_label: body.account_label ?? (body.partner === "copia" ? body.org! : `SPARETECH ${body.environment ?? "production"}`),
      scope, secret_source: mode === "paste" ? "vault" : "env", secret_env: mode === "env" ? body.secret_env!.trim() : null,
      connected_at: new Date().toISOString(), updated_at: new Date().toISOString(),
    });
    db.items = [...db.items.filter((i) => i.partner !== body.partner), next].sort((a, b) => a.partner.localeCompare(b.partner));
    return next;
  },
  sync(db: MockPartnerDb, id: string): { job_id: string; state: string } {
    const c = find(db.items, id, "partner connection");
    if (c.status === "disconnected") throw new ApiError("CONFLICT", "This partner is disconnected; connect it again first", 409, null);
    const now = new Date().toISOString();
    Object.assign(c, { status: "ok", last_sync_started_at: now, last_sync_at: now, last_error: null, last_error_code: null,
      counts: c.partner === "copia" ? { objects: 14, proposed: 0, linked_objects: 6, revisions: 0, versions: 0, changes: 0, no_program: 0, parse_failed: 0 }
        : { records: 1842, linked: 0, needs_review: 0, back_to_review: 0, unmatched_records: 1230, skipped: 0 } });
    return { job_id: `mock-sync-${id.slice(-4)}`, state: "succeeded" };
  },
  disconnect(db: MockPartnerDb, id: string): Connection {
    const c = find(db.items, id, "partner connection");
    Object.assign(c, { status: "disconnected", secret_source: null, secret_env: null, updated_at: new Date().toISOString() });
    return { ...c };
  },
  links(db: MockPartnerDb, connectionId: string, review = false): LinkPage {
    const items = db.links.filter((l) => l.connection_id === connectionId && (!review || l.status === "proposed" || l.status === "needs_review"));
    return { items: items.map((l) => ({ ...l })), next_cursor: null };
  },
  confirm(db: MockPartnerDb, linkId: string, machineId?: string): PartnerLink {
    const l = find(db.links, linkId, "partner link");
    if (l.object_kind !== "material" && !(machineId ?? l.machine_id)) throw new ApiError("STORE_INVALID_INPUT", "pick the machine this Copia object belongs to", 422, null);
    const mid = machineId ?? l.machine_id;
    Object.assign(l, { status: "confirmed", machine_id: mid, machine_name: MACHINES.find((m) => m.id === mid)?.name ?? l.machine_name, decided_at: new Date().toISOString(), label: "confirmed" });
    return { ...l };
  },
  reject(db: MockPartnerDb, linkId: string): PartnerLink {
    const l = find(db.links, linkId, "partner link");
    Object.assign(l, { status: "rejected", decided_at: new Date().toISOString(), label: "rejected" });
    return { ...l };
  },
  versionInCopia(db: MockPartnerDb, versionId: string): CopiaRevision {
    const r = db.revisions.find((x) => x.plc_version_id === versionId && x.url);
    if (!r) throw new ApiError("NOT_FOUND", "This PLC version did not come from Copia", 404, null);
    return { ...r };
  },
  facts: (db: MockPartnerDb, itemId: string): PartnerFact[] => db.facts.filter((f) => f.storeroom_item_id === itemId).map((f) => ({ ...f })),
  /** GET /partner-facts?catalog_number=: matched on the normalised catalog number. */
  factsForCatalog: (db: MockPartnerDb, catalog: string): PartnerFact[] =>
    db.facts.filter((f) => f.catalog_number && catalogKey(f.catalog_number) === catalogKey(catalog)).map((f) => ({ ...f })),
};
