/** Pure helpers for Settings > Integrations. */
import type { ConnectIn, Integration, IntegrationKind, IntegrationStatus, IntegrationTestIn, IntegrationTestReason } from "./types";

export const KIND_LABEL: Record<IntegrationKind, string> = { maintainx: "MaintainX", fiix: "Fiix" };

export type KeyMode = "paste" | "env";

const STATUS: Record<IntegrationStatus, { label: string; tone: "neutral" | "accent" | "success" | "danger" | "info" }> = {
  connected: { label: "Connected · not synced yet", tone: "info" },
  syncing: { label: "Syncing", tone: "accent" },
  ok: { label: "Synced", tone: "success" },
  error: { label: "Sync failed", tone: "danger" },
  disconnected: { label: "Disconnected", tone: "neutral" },
};

export function statusBadge(status: IntegrationStatus) {
  return STATUS[status] ?? { label: status, tone: "neutral" as const };
}

export const isConnected = (i: Integration | undefined) => !!i && i.status !== "disconnected";

/** Relative time in plain words ("Never", "Just now", "12 min ago", "3 h ago", "2 d ago"). */
export function agoLabel(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "Never";
  const mins = Math.floor((now - Date.parse(iso)) / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.floor(mins / 60)} h ago`;
  return `${Math.floor(mins / 1440)} d ago`;
}

/** The counts a planner cares about, in display order, from the last successful sync. */
export function countRows(counts: Record<string, number>): { label: string; value: number; hint?: string }[] {
  const c = (k: string) => counts[k] ?? 0;
  if (!Object.keys(counts).length) return [];
  return [
    { label: "Assets read", value: c("assets_read"), hint: `${c("machines_created")} new, ${c("machines_updated")} updated` },
    { label: "Need review", value: c("needs_review"), hint: "Make, model or type not resolved by fixed rules" },
    { label: "Work orders", value: c("work_orders_imported"), hint: `${c("work_orders_matched")} matched to a machine or part` },
    { label: "Skipped records", value: c("assets_rejected") + c("work_orders_rejected"), hint: "Missing an id, a date or anything to match on" },
  ];
}

const ENV_NAME = /^CMMS_[A-Z0-9_]{1,100}$/;
const FIIX_HOST = /^(https:\/\/)?[a-z0-9][a-z0-9-]{0,62}\.macmms\.com\/?(api\/?)?$/i;

/** Client-side check of the connect form (the API checks again). Returns a message or null. */
export function validateConnect(kind: IntegrationKind, mode: KeyMode, form: ConnectForm): string | null {
  const org = validateOrganizationId(kind, form.organizationId);
  if (org) return org;
  if (kind === "fiix") {
    if (!form.baseUrl.trim()) return "Enter your Fiix address, for example https://acme.macmms.com.";
    if (!FIIX_HOST.test(form.baseUrl.trim())) return "The Fiix address must look like https://<company>.macmms.com.";
  }
  if (mode === "paste") {
    const k = form.apiKey.trim();
    if (!k) return "Paste the API key.";
    if (kind === "fiix" && k.split(":").filter(Boolean).length !== 3) return "Fiix keys are entered as appKey:accessKey:secretKey.";
  } else if (!ENV_NAME.test(form.secretEnv.trim())) {
    return "The host secret name must start with CMMS_ and use capitals, digits or _.";
  }
  return null;
}

/** Suggested host secret name for a company, e.g. CMMS_MAINTAINX_ACME_FOODS. */
export function suggestEnvName(kind: IntegrationKind, company: string): string {
  const slug = company.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return `CMMS_${kind.toUpperCase()}${slug ? `_${slug}` : ""}`;
}

export type ConnectForm = { apiKey: string; secretEnv: string; baseUrl: string; organizationId?: string };

const ORG_ID = /^[0-9]{1,20}$/;

/** The MaintainX organization id is optional; when given it is a number. Returns a message or null. */
export function validateOrganizationId(kind: IntegrationKind, value: string | undefined): string | null {
  const v = (value ?? "").trim();
  if (!v) return null;
  if (kind !== "maintainx") return "Only MaintainX takes an organization id.";
  return ORG_ID.test(v) ? null : "The MaintainX organization id is a number.";
}

export function connectBody(kind: IntegrationKind, mode: KeyMode, form: ConnectForm): ConnectIn {
  const body: ConnectIn = { kind };
  if (mode === "paste") body.api_key = form.apiKey.trim();
  else body.secret_env = form.secretEnv.trim();
  if (kind === "fiix") body.base_url = form.baseUrl.trim();
  const org = (form.organizationId ?? "").trim();
  if (kind === "maintainx" && org) body.organization_id = org;
  return body;
}

/** Same fields as connect, for POST /integrations/test (nothing is stored by a test). */
export function testBody(kind: IntegrationKind, mode: KeyMode, form: ConnectForm): IntegrationTestIn {
  return connectBody(kind, mode, form);
}

/** A failed test in plain words: a short title and what to do, per vendor (same text as the API). */
export const REASON_TEXT: Record<IntegrationTestReason, { title: string; fix: Record<IntegrationKind, string> }> = {
  wrong_key: { title: "Wrong key", fix: {
    maintainx: "MaintainX did not accept the key. Copy it again from Settings > Integrations > API Keys (it is shown once; if lost, generate a new one) and paste the whole value.",
    fiix: "Fiix did not accept the keys. Paste all three values as appKey:accessKey:secretKey from Settings > Connect Management > MA Connect API Application Settings. A lost secret key cannot be shown again: register a new API application.",
  } },
  no_permission: { title: "No permission", fix: {
    maintainx: "The key works but its user may not read everything. Generate the key as a user who can see assets, locations, parts and work orders (an Administrator, or a role with view access).",
    fiix: "The keys work but their user may not read everything. Put the API application's user in a group that can view assets and work orders.",
  } },
  rate_limited: { title: "Rate limited", fix: {
    maintainx: "MaintainX is limiting requests right now (100 a minute per user). Wait a minute and test again.",
    fiix: "Fiix is throttling requests right now. Wait a minute and test again.",
  } },
  wrong_address: { title: "Wrong address", fix: {
    maintainx: "MaintainX's API was not found at that address. Leave the address empty: we always use https://api.getmaintainx.com/v1.",
    fiix: "Nothing answered as Fiix at that address. Use the address you sign in at, for example https://acme.macmms.com (no path).",
  } },
  needs_organization: { title: "Organization id needed", fix: {
    maintainx: "This key was made for several organizations. Enter the organization id (a number), or generate a key without \"Allow this token to be used on all my organizations\".",
    fiix: "Fiix refused the request.",
  } },
  unavailable: { title: "No answer", fix: {
    maintainx: "MaintainX did not answer. Check this server can reach api.getmaintainx.com over HTTPS, then test again.",
    fiix: "Fiix did not answer. Check the address and that this server can reach it over HTTPS.",
  } },
  unexpected_response: { title: "Unexpected answer", fix: {
    maintainx: "MaintainX answered in a shape we do not read. Nothing was saved; send the request id to support.",
    fiix: "That address answered, but not like Fiix's API. Check it is your Fiix address (https://<company>.macmms.com).",
  } },
  refused: { title: "Request refused", fix: {
    maintainx: "MaintainX refused the request. Check the key is a REST API key and test again.",
    fiix: "Fiix refused the request. Check the API application is enabled and test again.",
  } },
  too_large: { title: "Too many records", fix: { maintainx: "More records than one check reads.", fiix: "More records than one check reads." } },
};

/** Resource names as a planner reads them. */
export function resourceLabel(resource: string): string {
  const labels: Record<string, string> = {
    locations: "Locations", assets: "Assets", parts: "Parts", work_orders: "Work orders", criticalities: "Criticality levels",
    asset_categories: "Asset categories", work_order_assets: "Work order links", maintenance_types: "Maintenance types",
  };
  return labels[resource] ?? resource.replace(/_/g, " ");
}
