/**
 * Personas (brief 104): pure rules, unit-tested. A persona shapes the app for one person (landing page, sidebar,
 * density). It is NOT a permission: the API scopes and tenant roles decide what anyone may do, and every page
 * stays reachable through search.
 *
 * - engineer (line owner): lands on their line (`/lines/{home}`), full engineering sidebar.
 * - manager: lands on the plant scorecard (`/`), then line stories. KPIs and the story behind them, no device detail.
 * - maintenance: lands on My work (`/my-work`): today's incidents, PMs and work orders for their lines.
 */
export type Persona = "engineer" | "manager" | "maintenance" | "quality" | "controls";
export type TenantRole = "owner" | "admin" | "member" | "viewer";
export type LineRole = "owner" | "member";

export const PERSONAS: Persona[] = ["engineer", "manager", "maintenance", "quality", "controls"];

export const PERSONA_LABEL: Record<Persona, string> = {
  engineer: "Line owner",
  manager: "Plant manager",
  maintenance: "Maintenance",
  quality: "Quality",
  controls: "Controls",
};

export const PERSONA_HINT: Record<Persona, string> = {
  engineer: "Opens on your line, with every engineering tool.",
  manager: "Opens on the plant scorecard: KPIs and the story behind them.",
  maintenance: "Opens on My work: today's incidents, PMs and work orders.",
  quality: "Opens on your team queue: holds, rework and sign-offs.",
  controls: "Opens on your team queue: controls items, PLC changes and what changed.",
};

export interface Profile {
  user_id: string;
  tenant_role: string;
  persona: Persona;
  persona_source: "chosen" | "default";
  home_line_id: string | null;
  chosen_home_line_id: string | null;
  /** confirmed false: the member picked the line themselves and no owner/admin confirmed it yet. */
  lines: { line_id: string; role: LineRole; confirmed?: boolean }[];
  updated_at: string | null;
  /** Brief 330: the job an invite or an admin gave. */
  job?: "operator" | "technician" | "supervisor" | "engineer" | "manager" | "quality" | "controls" | null;
  /** Brief 335: Home opens on the line, the stop and the handover. */
  operator_home?: boolean;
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
  if (persona === "quality") return "/tickets/teams/t-quality";
  if (persona === "controls") return "/tickets/teams/t-controls";
  return homeLineId ? `/lines/${enc(homeLineId)}` : "/";
}

/**
 * What "/" does for this persona: null renders the page at "/" (scorecard for managers, the risk dashboard for an
 * engineer without a line), a path means "replace the URL with it". Never redirects while the guided tour runs.
 */
export function homeRedirect(persona: Persona | null, homeLineId: string | null | undefined, opts: { tour?: boolean } = {}): string | null {
  if (!persona || opts.tour) return null;
  if (persona === "engineer") return null;   // Home renders the home line's cockpit at "/" (Home stays Home in the nav)
  const to = landingPath(persona, homeLineId);
  return to === "/" ? null : to;
}

/** Lines first: the ones I own, then the ones I work on (the "My lines" switcher order). */
export function myLineIds(lines: { line_id: string; role: LineRole }[]): string[] {
  return [...lines.filter((l) => l.role === "owner"), ...lines.filter((l) => l.role !== "owner")].map((l) => l.line_id)
    .filter((id, i, all) => all.indexOf(id) === i);
}

// ---- line first (brief 104 addendum) -----------------------------------------------------------

export interface PickerLine { id: string; name: string; plant: string; plantId?: string }
export interface PickerGroup<L extends PickerLine = PickerLine> { key: string; title: string; lines: L[] }

/** The line picker: "My lines" (owned first, then worked on) then "All lines in <plant>" for the rest, per plant,
 *  plants and lines by name. Empty groups are left out. */
export function pickerGroups<L extends PickerLine>(lines: L[], mine: { line_id: string; role: LineRole }[]): PickerGroup<L>[] {
  const order = myLineIds(mine);
  const byId = new Map(lines.map((l) => [l.id, l]));
  const my = order.map((id) => byId.get(id)).filter((l): l is L => !!l);
  const mySet = new Set(my.map((l) => l.id));
  const rest = lines.filter((l) => !mySet.has(l.id));
  const plants = [...new Set(rest.map((l) => l.plant))].sort((a, b) => a.localeCompare(b));
  const groups: PickerGroup<L>[] = my.length ? [{ key: "mine", title: "My lines", lines: my }] : [];
  for (const p of plants) {
    groups.push({ key: `plant:${p}`, title: my.length ? `All lines in ${p}` : `Lines in ${p}`,
      lines: rest.filter((l) => l.plant === p).sort((a, b) => a.name.localeCompare(b.name)) });
  }
  return groups;
}

/** Users with one line skip the picker: one line of their own, or only one line in the whole tenant. */
export function pickerSkip(lineIds: string[], mine: { line_id: string; role: LineRole }[]): string | null {
  const visible = new Set(lineIds);
  const my = myLineIds(mine).filter((id) => visible.has(id));
  if (my.length === 1) return my[0];
  if (my.length === 0 && lineIds.length === 1) return lineIds[0];
  return null;
}

/** First login: an engineer or maintenance person with no lines yet is asked to pick theirs. */
export function needsLinePick(p: Pick<Profile, "persona" | "lines"> | null): boolean {
  return !!p && p.persona !== "manager" && p.lines.length === 0;
}
