/** Words and rules for the fleet page. The server decides everything; this only says it in plain language. */
import type { Collector, Release } from "./types";

export type Tone = "neutral" | "success" | "danger" | "info" | "accent";

/** A collector checks in every minute; five missed minutes is the same "silent" the on-call alert uses. */
export const SILENT_AFTER_S = 300;

export function ago(iso: string, now: number): string {
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 90) return `${s} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

export function isSilent(c: Collector, now: number): boolean {
  return now - Date.parse(c.last_heartbeat) > SILENT_AFTER_S * 1000;
}

export function configState(c: Collector): { label: string; tone: Tone } {
  if (c.config_error) return { label: "Refused by collector", tone: "danger" };
  if (c.pending_config) return { label: `Waiting for v${c.latest_config_version}`, tone: "info" };
  if (!c.latest_config_version) return { label: "Local config only", tone: "neutral" };
  return { label: `v${c.applied_config_version} applied`, tone: "success" };
}

export function updateState(c: Collector): { label: string; tone: Tone } | null {
  if (c.update_status === "rolled_back") return { label: `${c.update_version} rolled back`, tone: "danger" };
  if (c.update_status === "failed") {
    const refused = !c.update_detail || c.update_detail.startsWith("refused:");
    return { label: `${c.update_version || "Update"} ${refused ? "refused" : "not installed"}`, tone: "danger" };
  }
  if (c.update_status === "updated") return { label: `Updated to ${c.update_version}`, tone: "success" };
  return null;
}

/** Why the running version stayed, in the collector's own words. Nothing to explain after a good update. */
export function updateReason(c: Collector): string | null {
  if (c.update_status === "updated" || !c.update_detail) return null;
  const why = c.update_detail.replace(/^refused:\s*/, "");
  return why.charAt(0).toUpperCase() + why.slice(1);
}

/** What the server is offering this collector now, or that someone is holding it on its version. */
export function offerState(c: Collector): { label: string; tone: Tone } | null {
  if (c.updates_paused) return { label: "Updates paused", tone: "neutral" };
  return c.offered_version ? { label: `Waiting to install ${c.offered_version}`, tone: "info" } : null;
}

/** Why a release that is not halted still reaches nobody. */
export function releaseNote(r: Release): string | null {
  if (r.stage === "halted") return null;
  if (r.hosted && !r.file_ready) return "File not uploaded yet: not offered";
  return r.paused ? "Paused: not offered" : null;
}

export const STAGE_LABEL: Record<Release["stage"], string> = { canary: "Canary sites", all: "All sites", halted: "Halted" };

/** The config document as the text a person edits. */
export const toText = (document: unknown): string => JSON.stringify(document ?? {}, null, 2);

export function parseDocument(text: string): { document: Record<string, unknown> } | { error: string } {
  let value: unknown;
  try {
    value = JSON.parse(text);
  } catch {
    return { error: "This is not valid JSON. Check for a missing comma, quote or bracket." };
  }
  if (!value || typeof value !== "object" || Array.isArray(value)) return { error: "The config must be a JSON object, starting with {." };
  return { document: value as Record<string, unknown> };
}
