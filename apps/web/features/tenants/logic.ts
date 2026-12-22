/** Pure tenant/member rules for the UI. The API enforces the same rules; these give clear messages first. */
import { ApiError } from "../../lib/api/client";
import type { Member, Tenant, TenantRole } from "../../lib/types";

export const TENANT_STORAGE_KEY = "cl.active-tenant.v1";

export function canManageMembers(role: TenantRole | null | undefined): boolean {
  return role === "owner" || role === "admin";
}

/** Why `userId` cannot be removed (or leave), or null when it is allowed. */
export function removeBlock(members: Member[], userId: string): string | null {
  const m = members.find((x) => x.user_id === userId);
  if (m?.role === "owner" && members.filter((x) => x.role === "owner").length <= 1) {
    return "This is the only owner. Make another member an owner before removing this one, so the company is never left without an owner.";
  }
  return null;
}

/** Where an admin hands a member's line work over before removing them (brief 121). */
export const HANDOVER_PATH = "/workspace/handover";

/** The API refused a removal because the member still owns line work (409 LINE_HUB_HANDOVER_REQUIRED). */
export function isHandoverRequired(e: unknown): boolean {
  return e instanceof ApiError && e.code === "LINE_HUB_HANDOVER_REQUIRED";
}

/** Turns server errors from member changes into a sentence a plant engineer can act on. */
export function memberErrorMessage(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
  if (isHandoverRequired(e)) return "This person still owns line work (drafts, open change requests or steward roles). Hand it over first, then remove them.";
  if (e.code === "STORE_LAST_OWNER") return "You can't remove the last owner. Make another member an owner first.";
  if (e.status === 403) return "Only owners and admins can change members.";
  return null;
}

export function inviteLink(origin: string, token: string): string {
  return `${origin.replace(/\/$/, "")}/invite/${encodeURIComponent(token)}`;
}

/** The stored tenant if the user still belongs to it, else the first one. */
export function pickActiveTenant(tenants: Tenant[], stored: string | null): string | null {
  if (stored && tenants.some((t) => t.id === stored)) return stored;
  return tenants[0]?.id ?? null;
}

const NO_GATE = ["/onboarding", "/login", "/auth", "/invite"];

/** A signed-in user with no tenant goes to /onboarding (but not away from login or an invite link). */
export function needsOnboarding(tenants: Tenant[] | null, pathname: string): boolean {
  if (!tenants || tenants.length > 0) return false;
  return !NO_GATE.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

/**
 * The members API returns only user_id and role today. Email and name are read when present
 * (the mock carries them; the API needs a change for it, see the PR notes). Never show a raw user id.
 */
export type MemberProfile = Member & { email?: string | null; name?: string | null };

/** Your own name and email, from your session: the one profile the browser has without the API. */
export function withSelf(members: Member[], me: { id: string; email?: string; user_metadata?: { full_name?: unknown } } | null): MemberProfile[] {
  if (!me) return members;
  const full = me.user_metadata?.full_name;
  return members.map((m) => (m.user_id === me.id ? { ...m, name: typeof full === "string" ? full : null, email: me.email ?? null } : m));
}

export function memberLabel(m: MemberProfile): { primary: string; secondary: string | null } {
  const name = m.name?.trim() || null;
  const email = m.email?.trim() || null;
  if (name) return { primary: name, secondary: email };
  if (email) return { primary: email, secondary: null };
  return { primary: "Invited user", secondary: null };
}

/** An invite created in this browser session. The token is only returned once, so the link lives here. */
export type PendingInvite = { email: string; role: NonNullable<Member["role"]>; expires_at: string; link: string };

/** Adds an invite at the top, replaces an older one for the same email, and drops expired ones. */
export function addPendingInvite(list: PendingInvite[], inv: PendingInvite, now = Date.now()): PendingInvite[] {
  const email = inv.email.toLowerCase();
  return [inv, ...list.filter((x) => x.email.toLowerCase() !== email)].filter((x) => Date.parse(x.expires_at) > now);
}

export function expiresLabel(iso: string, now = Date.now()): string {
  const hours = Math.floor((Date.parse(iso) - now) / 3_600_000);
  if (Number.isNaN(hours) || hours < 0) return "Expired";
  if (hours < 24) return `Expires in ${hours} h`;
  return `Expires in ${Math.floor(hours / 24)} d`;
}
