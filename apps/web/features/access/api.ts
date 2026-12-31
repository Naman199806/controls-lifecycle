/**
 * Access calls (brief 230). Offline (no API configured) the demo computes the same matrix from the persona switcher:
 * the chosen role applies as its department and level, and "Plant manager" is the sample plant's admin. A browser test
 * or a demo can name any department and level in localStorage `rl.access.viewer`.
 */
import { API_CONFIGURED, api } from "@/lib/api";
import type { Profile } from "@/features/personas/logic";
import { DEPARTMENTS, LEVELS, viewerFor, viewOf, type Access, type AccessView } from "./logic";

export const DEMO_VIEWER_KEY = "rl.access.viewer";
const DEMO_ADMIN = "Dana Ortiz (sample)";

function demoOverride(): { department?: string; level?: string; admin?: boolean } | null {
  try {
    const v = JSON.parse(window.localStorage.getItem(DEMO_VIEWER_KEY) ?? "null") as { department?: string; level?: string; admin?: boolean } | null;
    if (!v || typeof v !== "object") return null;
    return { department: DEPARTMENTS.includes(v.department ?? "") ? v.department : undefined, level: LEVELS.includes(v.level ?? "") ? v.level : "individual", admin: v.admin === true };
  } catch { return null; }
}

/** The demo viewer: nothing chosen yet sees everything; a chosen role sees what that role really gets. */
export function demoView(profile: Profile): AccessView {
  const own = demoOverride();
  const admin = own ? !!own.admin : profile.persona_source !== "chosen" || profile.persona === "manager";
  const v = viewerFor(own ? { ...own, admin } : { persona: profile.persona, admin });
  // The sample org's ids don't match the demo's people: leads and above see them, individuals only themselves.
  return viewOf(v, { userId: profile.user_id, adminName: DEMO_ADMIN, visiblePeople: v.admin || v.level !== "individual" ? null : [profile.user_id] });
}

interface AccessMe {
  user_id: string; role: { department: string | null; level: string; admin: boolean };
  pages: Record<string, Access>; departments: Record<string, Access>; department_ids: Record<string, string>;
  visible_people: string[] | null; admin_name: string; refused?: string[];
}

export async function getAccess(): Promise<AccessView> {
  const m = await api.get<AccessMe>("/access/me");
  return {
    userId: m.user_id, admin: m.role.admin, department: m.role.department, level: m.role.level, pages: m.pages,
    departments: m.departments, departmentIds: m.department_ids, visiblePeople: m.visible_people, adminName: m.admin_name,
    refused: m.refused ?? [],
  };
}

export interface AccessRequested { admin_name: string; number: number | null; already: boolean }

export async function requestAccess(pageKey: string, yourName: string, adminName: string): Promise<AccessRequested> {
  if (!API_CONFIGURED) return { admin_name: adminName, number: null, already: false };
  return api.post<AccessRequested>("/access/requests", { body: { page_key: pageKey, your_name: yourName } });
}

export interface Grant { page_key: string; department: string; level: string | null; access: "read-only" | "open" }
export interface Matrix { grants: Grant[]; may_edit: boolean }

let demoGrants: Grant[] = [];                     // the demo keeps widenings until reload; no page reads them

export async function getMatrix(): Promise<Matrix> {
  if (!API_CONFIGURED) return { grants: [...demoGrants], may_edit: true };
  return api.get<Matrix>("/access/matrix");
}

export async function addGrant(g: Grant): Promise<Matrix> {
  if (!API_CONFIGURED) {
    demoGrants = [...demoGrants.filter((x) => !(x.page_key === g.page_key && x.department === g.department && x.level === g.level)), g];
    return getMatrix();
  }
  return api.put<Matrix>("/access/grants", { body: g });
}

export async function removeGrant(g: Grant): Promise<Matrix> {
  if (!API_CONFIGURED) {
    demoGrants = demoGrants.filter((x) => !(x.page_key === g.page_key && x.department === g.department && x.level === g.level));
    return getMatrix();
  }
  return api.delete<Matrix>("/access/grants", { body: { page_key: g.page_key, department: g.department, level: g.level } });
}
