/** Pure helpers for the API keys screen. */
import type { Translate } from "../../lib/i18n/locale";
import type { ApiKey } from "../../lib/types";

/** Scopes a key may be granted (mirrors the API's GRANTABLE_SCOPES; the API rejects anything else with 422). */
export const GRANTABLE_SCOPES = [
  "read", "plant:read", "plant:write", "ingest:write", "inventory:write", "jobs:read",
  "rules:read", "ai:use", "review:read", "review:write", "metrics:read",
] as const;

export const isRevoked = (k: ApiKey) => !!k.revoked_at;

/** A collector's key holds nothing but these (mirrors the API); only such a key names lines. */
export const isCollectorKey = (scopes: readonly string[]) => scopes.length > 0 && scopes.every((s) => s === "ingest:write" || s === "jobs:read");

/** Active keys first, newest first within each group. */
export function sortKeys(keys: ApiKey[]): ApiKey[] {
  return [...keys].sort((a, b) => Number(isRevoked(a)) - Number(isRevoked(b)) || b.created_at.localeCompare(a.created_at));
}

export function lastUsedLabel(k: ApiKey, t: Translate, now = Date.now()): string {
  if (!k.last_used_at) return t("apikeys.never");
  const mins = Math.floor((now - Date.parse(k.last_used_at)) / 60000);
  if (mins < 1) return t("apikeys.just_now");
  if (mins < 60) return t("apikeys.min_ago", { n: mins });
  if (mins < 1440) return t("apikeys.h_ago", { n: Math.floor(mins / 60) });
  return t("apikeys.d_ago", { n: Math.floor(mins / 1440) });
}

/** What is missing before the key can be made, as a word to translate; null when nothing is. */
export function validateKeyInput(name: string, scopes: string[], lineIds: string[] = []): string | null {
  if (!name.trim()) return "apikeys.name_needed";
  if (name.trim().length > 200) return "apikeys.name_long";
  if (!scopes.length) return "apikeys.scope_needed";
  if (isCollectorKey(scopes) && !lineIds.length) return "apikeys.line_needed";
  return null;
}

/** What the "Lines" cell says: null for a key that is not a collector's. */
export function linesLabel(k: ApiKey, names: ReadonlyMap<string, string>, t: Translate): string | null {
  if (!k.collector) return null;
  if (!k.line_ids) return t("apikeys.every_line");
  return k.line_ids.map((id) => names.get(id) ?? t("apikeys.unknown_line")).join(", ");
}

/** What the tie dialog ticks to begin with: the key's lines, or else the ones it really sent for. */
export const proposedLines = (k: ApiKey): string[] => k.line_ids ?? k.sent_line_ids ?? [];
