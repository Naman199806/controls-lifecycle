/**
 * Roles (brief 173): who is looking at Home. A role only shapes what Home leads with and the order of the sidebar;
 * it is not a permission (the API scopes decide what anyone may do) and no page is hidden by it. Pure: unit-tested.
 */
import type { Persona } from "../personas/logic";

export type Role = "manager" | "maintenance" | "line-owner";

export const ROLES: Role[] = ["manager", "maintenance", "line-owner"];

export const ROLE_LABEL: Record<Role, string> = {
  manager: "Plant manager",
  maintenance: "Maintenance",
  "line-owner": "Line owner",
};

export const ROLE_HINT: Record<Role, string> = {
  manager: "Downtime this week against normal, the line to look at, and the pilot.",
  maintenance: "Open stops and work orders, repeat faults, and spares at risk.",
  "line-owner": "Your line: minutes lost today and this week, the biggest loss, open stops.",
};

/** localStorage key of the preference (per browser; the API has no per-user setting for it yet). */
export const ROLE_KEY = "rl.role.v1";

export function isRole(v: unknown): v is Role {
  return typeof v === "string" && (ROLES as string[]).includes(v);
}

/** The stored value, or null when nothing valid is stored. */
export function parseRole(raw: string | null | undefined): Role | null {
  return isRole(raw) ? raw : null;
}

/** The role that fits a persona (brief 104), used until the person picks one. */
export function roleForPersona(persona: Persona | null | undefined): Role | null {
  if (persona === "manager") return "manager";
  if (persona === "maintenance") return "maintenance";
  if (persona === "engineer") return "line-owner";
  return null;
}
