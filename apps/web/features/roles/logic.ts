/**
 * Roles (brief 173, 183): who is looking. A role is the persona under another name (line owner = engineer), 1:1: the
 * persona is the single source of truth. It shapes Home and which sidebar sections and tabs show; it is not a permission
 * (the API scopes decide what anyone may do) and no page is blocked by it. Pure: unit-tested.
 */
import type { Persona } from "../personas/logic";

export type Role = "manager" | "maintenance" | "line-owner" | "quality" | "controls";

export const ROLES: Role[] = ["manager", "maintenance", "line-owner", "quality", "controls"];

export const ROLE_LABEL: Record<Role, string> = {
  manager: "Plant manager",
  maintenance: "Maintenance",
  "line-owner": "Line owner",
  quality: "Quality",
  controls: "Controls",
};

export const ROLE_HINT: Record<Role, string> = {
  manager: "Downtime this week against normal, the line to look at, and the pilot.",
  maintenance: "Open stops and work orders, repeat faults, and spares at risk.",
  "line-owner": "Your line: minutes lost today and this week, the biggest loss, open stops.",
  quality: "Quality holds, rework and incidents on your plant.",
  controls: "PLC changes, what changed, and the data and connections behind it.",
};

/** The pre-183 localStorage key of the separate role preference. Read once, moved into the persona, then ignored. */
export const ROLE_KEY = "rl.role.v1";

export function isRole(v: unknown): v is Role {
  return typeof v === "string" && (ROLES as string[]).includes(v);
}

/** The stored value, or null when nothing valid is stored. */
export function parseRole(raw: string | null | undefined): Role | null {
  return isRole(raw) ? raw : null;
}

/** The role of a persona (1:1). */
export function roleForPersona(persona: Persona | null | undefined): Role | null {
  if (persona === "manager") return "manager";
  if (persona === "maintenance") return "maintenance";
  if (persona === "engineer") return "line-owner";
  if (persona === "quality") return "quality";
  if (persona === "controls") return "controls";
  return null;
}

/** The persona of a role (1:1; the line owner is the engineer persona). */
export function personaForRole(role: Role): Persona {
  return role === "line-owner" ? "engineer" : role;
}

/** The persona a stored pre-183 role preference migrates to, or null when nothing valid is stored. */
export function migratedPersona(raw: string | null | undefined): Persona | null {
  const r = parseRole(raw);
  return r ? personaForRole(r) : null;
}

/* ---------- brief 200: Quality and Controls ---------- */

/** Role decides what you see; team decides what lands on you. Quality and Controls are real roles and real personas now. */
export type AppRole = Role;
export type ExtraRole = "quality" | "controls";
export const EXTRA_ROLES: ExtraRole[] = ["quality", "controls"];
export const APP_ROLES: AppRole[] = ROLES;
export const APP_ROLE_LABEL = ROLE_LABEL;
export const APP_ROLE_HINT = ROLE_HINT;
export const isExtraRole = (v: unknown): v is ExtraRole => v === "quality" || v === "controls";
export const isAppRole = isRole;
export const appRoleForPersona = (persona: Persona | null | undefined): Role | null => roleForPersona(persona);
export const personaForAppRole = personaForRole;
