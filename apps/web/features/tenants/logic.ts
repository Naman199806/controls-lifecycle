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

/** Turns server errors from member changes into a sentence a plant engineer can act on. */
export function memberErrorMessage(e: unknown): string | null {
  if (!(e instanceof ApiError)) return null;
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
