/** Invite services (brief 190) on top of the existing invite routes. Offline they use the in-memory tenant mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { ApiError } from "@/lib/api/client";
import type { InviteIn } from "@/lib/types";
import { setMyLines, setMyProfile } from "@/features/personas/api";
import { PERSONA_LABEL, type Persona } from "@/features/personas/logic";
import { acceptInvite, inviteMember, myTenants, removeMember } from "@/features/tenants/api";
import { buildInviteLink, type InvitePreset, type InviteRecord } from "./invite-logic";
import { dropInvite, markJoined, readInvites, saveInvite } from "./invite-store";

const enc = encodeURIComponent;

export interface SendResult { sent: InviteRecord[]; failed: { email: string; message: string }[] }

/**
 * One invite per email, tenant role "member" (the role here is a persona: it shapes the app, it grants nothing).
 * Persona and lines also go in the body for when the API stores them (see the PR's integration notes).
 */
export async function sendInvites(
  tenantId: string, emails: string[], preset: Omit<InvitePreset, "companyId">, origin = window.location.origin,
): Promise<SendResult> {
  const out: SendResult = { sent: [], failed: [] };
  for (const email of emails) {
    try {
      const body = { email, role: "member", persona: preset.persona, line_ids: preset.lineIds } as unknown as InviteIn;
      const r = await inviteMember(tenantId, body);
      const rec: InviteRecord = {
        id: r.invite.id, email: r.invite.email, persona: preset.persona, lineIds: preset.lineIds, token: r.token,
        link: buildInviteLink(origin, r.token, { ...preset, companyId: tenantId }),
        createdAt: new Date().toISOString(), expiresAt: r.invite.expires_at,
      };
      saveInvite(tenantId, rec);
      out.sent.push(rec);
    } catch (e) {
      out.failed.push({ email, message: e instanceof Error ? e.message : "Could not invite" });
    }
  }
  return out;
}

/** A fresh link for the same person, role and lines. The older link is dropped from the list. */
export async function resendInvite(tenantId: string, rec: InviteRecord, by: string, company: string): Promise<InviteRecord> {
  const r = await sendInvites(tenantId, [rec.email], { persona: rec.persona, lineIds: rec.lineIds, by, company });
  if (r.failed.length) throw new Error(r.failed[0].message);
  return r.sent[0];
}

/** Takes the invite off the list. Returns false when the server could not cancel the link itself (no route yet). */
export async function revokeInvite(tenantId: string, rec: InviteRecord): Promise<boolean> {
  dropInvite(tenantId, rec.id);
  if (!API_CONFIGURED) return true;
  try { await api.delete(`/tenants/${enc(tenantId)}/invites/${enc(rec.id)}`); return true; }
  catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 405)) return false;
    throw e;
  }
}

export { removeMember };

/**
 * Accept the invite, then apply the role and lines the inviter chose (the person's own profile calls).
 * Offline, only a link made in this browser works, and a revoked one does not.
 */
export async function acceptWithPreset(token: string, preset: InvitePreset) {
  if (!API_CONFIGURED && !readInvites(preset.companyId).some((r) => r.token === token)) {
    throw new ApiError("NOT_FOUND", "This invite link has expired or was cancelled. Ask your team owner for a new one.", 404, null);
  }
  let tenant;
  try { tenant = await acceptInvite(token); }
  catch (e) {
    if (API_CONFIGURED || !(e instanceof ApiError && e.status === 404)) throw e;
    tenant = (await myTenants()).find((t) => t.id === preset.companyId);   // offline: the mock restarted since the link was made
    if (!tenant) throw e;
  }
  if (!API_CONFIGURED) markJoined(preset.companyId, token);
  try {
    await setMyProfile({ persona: preset.persona, ...(preset.lineIds[0] ? { home_line_id: preset.lineIds[0] } : {}) });
    if (preset.lineIds.length) await setMyLines(preset.lineIds);
  } catch { /* the join worked; they can pick a role and lines from the sidebar */ }
  return tenant;
}

export const roleLabel = (p: Persona) => PERSONA_LABEL[p];
