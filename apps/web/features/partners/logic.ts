/** Pure helpers for Settings > Integrations > Partners. */
import type { ConnectIn, Connection, ConnectionStatus, LinkStatus, PartnerKind, PartnerLink } from "./types";

export type KeyMode = "paste" | "env";
type Tone = "neutral" | "accent" | "success" | "danger" | "info";

export const PARTNER_LABEL: Record<PartnerKind, string> = { copia: "Copia", sparetech: "SPARETECH" };

const STATUS: Record<ConnectionStatus, { label: string; tone: Tone }> = {
  connected: { label: "Connected · not synced yet", tone: "info" },
  syncing: { label: "Syncing", tone: "accent" },
  ok: { label: "Synced", tone: "success" },
  error: { label: "Sync failed", tone: "danger" },
  disconnected: { label: "Disconnected", tone: "neutral" },
};

export const statusBadge = (s: ConnectionStatus) => STATUS[s] ?? { label: s, tone: "neutral" as const };

const LINK: Record<LinkStatus, { label: string; tone: Tone }> = {
  unmatched: { label: "No match · pick a machine", tone: "neutral" },
  proposed: { label: "Rule proposal · needs review", tone: "accent" },
  linked: { label: "Matched by catalog number", tone: "success" },
  needs_review: { label: "Conflict · needs review", tone: "danger" },
  confirmed: { label: "Confirmed", tone: "success" },
  rejected: { label: "Rejected", tone: "neutral" },
};

export const linkBadge = (s: LinkStatus) => LINK[s] ?? { label: s, tone: "neutral" as const };

export const isConnected = (c: Connection | undefined) => !!c && c.status !== "disconnected";

// ---- embeds on other pages (troubleshoot, PLC changes, spares, risk, /review) ----

type VersionLike = { id: string; source: string; imported_at: string };

/** Copia revisions arrive as PLC versions with source "sync" (worker partner_sync); others never came from Copia. */
export const mayComeFromCopia = (v: Pick<VersionLike, "source">) => v.source === "sync";

/** The PLC version a cited rung reads from when the machine is on Copia: its newest synced version, else null. */
export function copiaVersionFor(versions: VersionLike[]): string | null {
  let best: VersionLike | null = null;
  for (const v of versions) if (mayComeFromCopia(v) && (!best || v.imported_at > best.imported_at)) best = v;
  return best?.id ?? null;
}

/** Partner connections with proposals or conflicts waiting for a person (/review), Copia first. */
export function partnerReviewTargets(items: Connection[]): Connection[] {
  return items.filter((c) => isConnected(c) && c.waiting_for_review > 0)
    .sort((a, b) => (a.partner === b.partner ? 0 : a.partner === "copia" ? -1 : 1));
}

/** What waits for a person, first; then by name. */
export function sortForReview(links: PartnerLink[]): PartnerLink[] {
  const rank: Record<LinkStatus, number> = { needs_review: 0, proposed: 1, unmatched: 2, linked: 3, confirmed: 4, rejected: 5 };
  return [...links].sort((a, b) => rank[a.status] - rank[b.status] || (a.partner_name ?? "").localeCompare(b.partner_name ?? ""));
}

/** The counts that matter per partner, in display order. */
export function countRows(partner: PartnerKind, c: Record<string, number>): { label: string; value: number; hint?: string }[] {
  if (!Object.keys(c).length) return [];
  const n = (k: string) => c[k] ?? 0;
  if (partner === "copia") {
    return [
      { label: "Copia objects", value: n("objects"), hint: `${n("linked_objects")} mapped to machines` },
      { label: "New revisions", value: n("revisions"), hint: `${n("versions")} PLC versions, ${n("changes")} changes` },
      { label: "Need review", value: n("proposed"), hint: "Name matches a person confirms" },
      { label: "Not parsed", value: n("no_program") + n("parse_failed"), hint: "No L5X in the backup, or unreadable" },
    ];
  }
  return [
    { label: "Materials read", value: n("records"), hint: `${n("unmatched_records")} not in your storerooms` },
    { label: "Matched parts", value: n("linked"), hint: "Same catalog number, nothing disagrees" },
    { label: "Conflicts", value: n("needs_review"), hint: `${n("back_to_review")} changed since confirmed` },
    { label: "Skipped intents", value: n("skipped"), hint: "No part number to match on" },
  ];
}

const ENV_NAME = /^PARTNER_[A-Z0-9_]{1,100}$/;
const ORG = /^[^/?#%\\\s]{1,100}$/;

export interface ConnectForm {
  token: string;
  secretEnv: string;
  org: string;
  baseUrl: string;
  environment: "production" | "sandbox";
  lifecycleField: string;
  classificationField: string;
  plants: string;
}

export const emptyForm = (): ConnectForm => ({ token: "", secretEnv: "", org: "", baseUrl: "", environment: "production", lifecycleField: "", classificationField: "", plants: "" });

/** Client-side check of the connect form (the API checks again). Returns a message or null. */
export function validateConnect(partner: PartnerKind, mode: KeyMode, f: ConnectForm): string | null {
  if (partner === "copia") {
    if (!ORG.test(f.org.trim())) return "Enter your Copia organization name.";
    const u = f.baseUrl.trim();
    if (u && !/^(https:\/\/)?[a-z0-9.-]+\.[a-z]{2,}\/?$/i.test(u)) return "The Copia address must look like https://app.copia.io.";
  }
  if (mode === "paste") {
    const k = f.token.trim();
    if (!k) return partner === "copia" ? "Paste the Copia token." : "Paste the SPARETECH credentials.";
    if (partner === "sparetech" && (!k.includes(":") || k.startsWith(":") || k.endsWith(":"))) return "SPARETECH credentials are entered as client_id:client_secret.";
  } else if (!ENV_NAME.test(f.secretEnv.trim())) {
    return "The host secret name must start with PARTNER_ and use capitals, digits or _.";
  }
  return null;
}

export function connectBody(partner: PartnerKind, mode: KeyMode, f: ConnectForm): ConnectIn {
  const body: ConnectIn = { partner };
  if (mode === "paste") body.api_key = f.token.trim();
  else body.secret_env = f.secretEnv.trim();
  if (partner === "copia") {
    body.org = f.org.trim();
    if (f.baseUrl.trim()) body.base_url = f.baseUrl.trim();
  } else {
    body.environment = f.environment;
    const map: Record<string, string | null> = {};
    if (f.lifecycleField.trim()) map.lifecycle = f.lifecycleField.trim();
    if (f.classificationField.trim()) map.classification = f.classificationField.trim();
    if (Object.keys(map).length) body.field_map = map;
    const plants = f.plants.split(/[,;\s]+/).map((p) => p.trim()).filter(Boolean);
    if (plants.length) body.plants = plants;
  }
  return body;
}

/** Short revision id for display (12 characters of a SHA). */
export const shortRev = (rev: string) => (rev.startsWith("run:") ? rev : rev.slice(0, 12));

/** Relative time in plain words. */
export function agoLabel(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "Never";
  const mins = Math.floor((now - Date.parse(iso)) / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.floor(mins / 60)} h ago`;
  return `${Math.floor(mins / 1440)} d ago`;
}

/** Only https links are rendered (partner data is untrusted). */
export const safeUrl = (u: string | null | undefined): string | null => (u && /^https:\/\//i.test(u) ? u : null);
