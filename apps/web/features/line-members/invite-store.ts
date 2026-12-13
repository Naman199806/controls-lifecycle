/** Invites made from this browser, per company. The API shows an invite token once and keeps only a hash, so the link,
 *  role and lines live here (they are not secrets beyond the link itself). Never holds anything but invites. */
import { upsertInvite, type InviteRecord } from "./invite-logic";

const key = (tenantId: string) => `cl.team-invites.v1:${tenantId}`;

export function readInvites(tenantId: string): InviteRecord[] {
  try {
    const v = JSON.parse(window.localStorage.getItem(key(tenantId)) ?? "[]");
    return Array.isArray(v) ? (v as InviteRecord[]).filter((r) => r && typeof r.email === "string" && typeof r.token === "string") : [];
  } catch { return []; }
}

export function writeInvites(tenantId: string, list: InviteRecord[]): void {
  try { window.localStorage.setItem(key(tenantId), JSON.stringify(list.slice(0, 200))); } catch { /* storage blocked: list lasts until reload */ }
}

export function saveInvite(tenantId: string, rec: InviteRecord): InviteRecord[] {
  const next = upsertInvite(readInvites(tenantId), rec);
  writeInvites(tenantId, next);
  return next;
}

export function dropInvite(tenantId: string, id: string): InviteRecord[] {
  const next = readInvites(tenantId).filter((r) => r.id !== id);
  writeInvites(tenantId, next);
  return next;
}

export function markJoined(tenantId: string, token: string, now = new Date().toISOString()): void {
  writeInvites(tenantId, readInvites(tenantId).map((r) => (r.token === token ? { ...r, joinedAt: now, lastActiveAt: now } : r)));
}
