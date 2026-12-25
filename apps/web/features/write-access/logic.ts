/** Brief 328: what the signed-in person may change, and who can when they may not. Pure; the server decides again. */
import type { PermissionsView } from "@/features/permissions/types";

/** "Only owners and admins can change this." / "Owners, admins and these roles can change this: …". */
export function whoCan(view: Pick<PermissionsView, "matrix" | "roles">, action: string): string {
  const row = view.matrix.find((r) => r.action === action);
  const roles = row ? view.roles.filter((r) => row.roles[r.id]?.allowed).map((r) => r.label) : [];
  if (roles.length === 0) return "Only owners and admins can change this.";
  return `Owners, admins and these roles can change this: ${roles.join(", ")}.`;
}

/** Unknown (still loading, or it could not be fetched) is allowed: the server checks every change itself. */
export function mayDo(view: Pick<PermissionsView, "me"> | null, action: string): boolean {
  return view === null || view.me.allowed.includes(action);
}

/**
 * Pages whose controls all change one kind of thing, so the whole page is held. A page with floor work on it is never
 * listed here: its setup forms are wrapped one by one with `<Needs>`.
 */
export const PAGE_GATES: readonly (readonly [RegExp, string])[] = [
  [/^\/settings\/(security|api-keys|developers|references|plan|case-studies)$/, "company.settings"],
  [/^\/settings\/integrations(\/partners)?$/, "company.settings"],
  [/^\/embed\/setup$/, "company.settings"],
  [/^\/settings\/integrations\/connections$/, "connections.edit"],
  [/^\/tickets\/teams\/settings$/, "routing.edit"],
  [/^\/(lines\/new|lines\/[^/]+\/(setup|layout-editor|draft-layout)|hmi\/setup\/[^/]+|floor\/labels)$/, "plant_settings.lines"],
  [/^\/(cad(\/[^/]+)?|lines\/[^/]+\/pm|lines\/[^/]+\/engineering\/(fmea|doe)(\/[^/]+)?)$/, "plant_settings.maintenance"],
  [/^\/(sourcing(\/[^/]+)?|lines\/[^/]+\/sourcing)$/, "plant_settings.spares"],
  [/^\/(import\/assets|work-orders\/import|add-data\/(table|files)|upload)$/, "plant_settings.import"],
  [/^\/(migrate(\/[^/]+)?|lines\/[^/]+\/(proposals|roadmap))$/, "projects.edit"],
];

export const gateForPath = (path: string): string | null => PAGE_GATES.find(([rx]) => rx.test(path))?.[1] ?? null;
