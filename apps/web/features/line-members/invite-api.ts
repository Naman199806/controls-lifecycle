/** Invite services (brief 190) on top of the existing invite routes. Offline they use the in-memory tenant mock. */
import { api, API_CONFIGURED } from "@/lib/api";
import { ApiError } from "@/lib/api/client";
import type { InviteIn } from "@/lib/types";
import { JOB_LABEL, type Job } from "@/features/personas/jobs";
import { MOCK_ME, setMockJob, setMyLines, setMyProfile } from "@/features/personas/api";
import { PERSONA_LABEL, type Persona } from "@/features/personas/logic";
import { acceptInvite, inviteMember, myTenants, removeMember } from "@/features/tenants/api";
import { buildInviteLink, type InvitePreset, type InviteRecord } from "./invite-logic";
import { dropInvite, markJoined, readInvites, saveInvite } from "./invite-store";

const enc = encodeURIComponent;

export interface SendResult { sent: InviteRecord[]; failed: { email: string; message: string }[] }

/** One invite per email, tenant role "member". The job and line are stored with the invite and applied on accept. */
export async function sendInvites(
  tenantId: string, emails: string[], preset: Omit<InvitePreset, "companyId">, origin = window.location.origin,
): Promise<SendResult> {
  const out: SendResult = { sent: [], failed: [] };
  for (const email of emails) {
    try {
      const body: InviteIn = { email, role: "member", job: preset.job ?? null, line_id: preset.job ? preset.lineIds[0] ?? null : null };
      const r = await inviteMember(tenantId, body);
      const rec: InviteRecord = {
        id: r.invite.id, email: r.invite.email, persona: preset.persona, job: preset.job, lineIds: preset.lineIds, token: r.token,
        plant: preset.plant, lineNames: preset.lineNames,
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
  const r = await sendInvites(tenantId, [rec.email], { persona: rec.persona, job: rec.job, lineIds: rec.lineIds, plant: rec.plant, lineNames: rec.lineNames, by, company });
  if (r.failed.length) throw new Error(r.failed[0].message);
  return r.sent[0];
}

/** Cancels the link. Returns false when the server no longer had it (already accepted or cancelled). */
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
export async function acceptWithPreset(token: string, preset: InvitePreset, name?: string) {
  if (!API_CONFIGURED && !readInvites(preset.companyId).some((r) => r.token === token)) {
    throw new ApiError("NOT_FOUND", "This invite link has expired or was cancelled. Ask your team owner for a new one.", 404, null);
  }
  let tenant;
  try { tenant = await acceptInvite(token, name); }
  catch (e) {
    if (API_CONFIGURED || !(e instanceof ApiError && e.status === 404)) throw e;
    tenant = (await myTenants()).find((t) => t.id === preset.companyId);   // offline: the mock restarted since the link was made
    if (!tenant) throw e;
  }
  if (!API_CONFIGURED) markJoined(preset.companyId, token);
  // With the API, an invite that names a job has been applied by the server.
  if (API_CONFIGURED && (preset.job || tenant.job)) return tenant;
  try {
    await setMyProfile({ persona: preset.persona, ...(preset.lineIds[0] ? { home_line_id: preset.lineIds[0] } : {}) });
    if (preset.lineIds.length) await setMyLines(preset.lineIds);
    if (preset.job) setMockJob(MOCK_ME, preset.job, preset.lineIds[0] ?? null);
  } catch { /* the join worked; they can pick a role and lines from the sidebar */ }
  return tenant;
}

export const roleLabel = (p: Persona, job?: Job) => (job ? JOB_LABEL[job] : PERSONA_LABEL[p]);
