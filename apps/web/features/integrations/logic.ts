/** Pure helpers for Settings > Integrations. */
import type { ConnectIn, Integration, IntegrationKind, IntegrationStatus } from "./types";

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
export function validateConnect(kind: IntegrationKind, mode: KeyMode, form: { apiKey: string; secretEnv: string; baseUrl: string }): string | null {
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

export function connectBody(kind: IntegrationKind, mode: KeyMode, form: { apiKey: string; secretEnv: string; baseUrl: string }): ConnectIn {
  const body: ConnectIn = { kind };
  if (mode === "paste") body.api_key = form.apiKey.trim();
  else body.secret_env = form.secretEnv.trim();
  if (kind === "fiix") body.base_url = form.baseUrl.trim();
  return body;
}
