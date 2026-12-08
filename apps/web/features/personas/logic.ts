/**
 * Personas (brief 104): pure rules, unit-tested. A persona shapes the app for one person (landing page, sidebar,
 * density). It is NOT a permission: the API scopes and tenant roles decide what anyone may do, and every page
 * stays reachable through search.
 *
 * - engineer (line owner): lands on their line (`/lines/{home}`), full engineering sidebar.
 * - manager: lands on the plant scorecard (`/`), then line stories. KPIs and the story behind them, no device detail.
 * - maintenance: lands on My work (`/my-work`): today's incidents, PMs and work orders for their lines.
 */
export type Persona = "engineer" | "manager" | "maintenance";
export type TenantRole = "owner" | "admin" | "member" | "viewer";
export type LineRole = "owner" | "member";

export const PERSONAS: Persona[] = ["engineer", "manager", "maintenance"];

export const PERSONA_LABEL: Record<Persona, string> = {
  engineer: "Line engineer",
  manager: "Manager",
  maintenance: "Maintenance",
};

export const PERSONA_HINT: Record<Persona, string> = {
  engineer: "Opens on your line, with every engineering tool.",
  manager: "Opens on the plant scorecard: KPIs and the story behind them.",
  maintenance: "Opens on My work: today's incidents, PMs and work orders.",
};

export interface Profile {
  user_id: string;
  tenant_role: string;
  persona: Persona;
  persona_source: "chosen" | "default";
  home_line_id: string | null;
  chosen_home_line_id: string | null;
  lines: { line_id: string; role: LineRole }[];
  updated_at: string | null;
}

export function isPersona(v: unknown): v is Persona {
  return typeof v === "string" && (PERSONAS as string[]).includes(v);
}

export function isAdminRole(role: string | null | undefined): boolean {
  return role === "owner" || role === "admin";
}

/** Owners and admins run the plant: manager. Everyone else starts as a line engineer. Same rule as store.personas. */
export function defaultPersona(tenantRole: string | null | undefined): Persona {
  return isAdminRole(tenantRole) ? "manager" : "engineer";
}

/** Chosen home line, else the first line owned, else the first worked on (assignments in creation order). */
export function resolveHomeLine(chosen: string | null | undefined, lines: { line_id: string; role: LineRole }[]): string | null {
  if (chosen) return chosen;
  return lines.find((l) => l.role === "owner")?.line_id ?? lines[0]?.line_id ?? null;
}

const enc = encodeURIComponent;

/** Where this persona's app opens (and where its first sidebar item points). */
export function landingPath(persona: Persona, homeLineId: string | null | undefined): string {
  if (persona === "manager") return "/";
  if (persona === "maintenance") return "/my-work";
  return homeLineId ? `/lines/${enc(homeLineId)}` : "/";
}

/**
 * What "/" does for this persona: null renders the page at "/" (scorecard for managers, the risk dashboard for an
 * engineer without a line), a path means "replace the URL with it". Never redirects while the guided tour runs.
 */
export function homeRedirect(persona: Persona | null, homeLineId: string | null | undefined, opts: { tour?: boolean } = {}): string | null {
  if (!persona || opts.tour) return null;
  const to = landingPath(persona, homeLineId);
  return to === "/" ? null : to;
}

/** Lines first: the ones I own, then the ones I work on (the "My lines" switcher order). */
export function myLineIds(lines: { line_id: string; role: LineRole }[]): string[] {
  return [...lines.filter((l) => l.role === "owner"), ...lines.filter((l) => l.role !== "owner")].map((l) => l.line_id)
    .filter((id, i, all) => all.indexOf(id) === i);
}
