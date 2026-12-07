/** Pure helpers for the API keys screen. */
import type { ApiKey } from "../../lib/types";

/** Scopes a key may be granted (mirrors the API's GRANTABLE_SCOPES; the API rejects anything else with 422). */
export const GRANTABLE_SCOPES = [
  "read", "plant:read", "plant:write", "ingest:write", "inventory:write", "jobs:read",
  "rules:read", "ai:use", "review:read", "review:write", "metrics:read",
] as const;

export const isRevoked = (k: ApiKey) => !!k.revoked_at;

/** Active keys first, newest first within each group. */
export function sortKeys(keys: ApiKey[]): ApiKey[] {
  return [...keys].sort((a, b) => Number(isRevoked(a)) - Number(isRevoked(b)) || b.created_at.localeCompare(a.created_at));
}

export function lastUsedLabel(k: ApiKey, now = Date.now()): string {
  if (!k.last_used_at) return "Never";
  const mins = Math.floor((now - Date.parse(k.last_used_at)) / 60000);
  if (mins < 1) return "Just now";
  if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.floor(mins / 60)} h ago`;
  return `${Math.floor(mins / 1440)} d ago`;
}

export function validateKeyInput(name: string, scopes: string[]): string | null {
  if (!name.trim()) return "Give the key a name, for example the collector PC it runs on.";
  if (name.trim().length > 200) return "Name is too long (200 characters max).";
  if (!scopes.length) return "Pick at least one scope.";
  return null;
}
