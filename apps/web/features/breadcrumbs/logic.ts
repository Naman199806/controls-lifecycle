/**
 * Brief 231: company › plant › department › line › machine (› tab). Pure and unit-tested. A level the person can't
 * open (brief 230's `canOpen`) is plain text.
 */
import type { Department } from "../org/types";
import type { CanOpen } from "../sidebar-prefs/logic";

export type CrumbLevel = "company" | "plant" | "department" | "line" | "machine" | "tab";
export interface Crumb { level: CrumbLevel; label: string; href: string | null; current: boolean }

interface Named { id: string; name: string }
export interface CrumbInput { company: string; plant?: Named | null; department?: Named | null; line?: Named | null; machine?: Named | null; tab?: string | null }

/** The page key each level asks `canOpen` about. */
export const CRUMB_KEY: Record<Exclude<CrumbLevel, "tab">, string> = {
  company: "company", plant: "plant", department: "department", line: "my-lines", machine: "machines",
};

const ROOT: Record<Exclude<CrumbLevel, "tab" | "company">, string> = { plant: "/plants", department: "/departments", line: "/lines", machine: "/machines" };

export function buildCrumbs(input: CrumbInput, can: CanOpen): Crumb[] {
  const out: Crumb[] = [{ level: "company", label: input.company, href: can(CRUMB_KEY.company) ? "/company" : null, current: false }];
  for (const level of ["plant", "department", "line", "machine"] as const) {
    const at = input[level];
    if (at) out.push({ level, label: at.name, href: can(CRUMB_KEY[level]) ? `${ROOT[level]}/${encodeURIComponent(at.id)}` : null, current: false });
  }
  if (input.tab) out.push({ level: "tab", label: input.tab, href: null, current: false });
  out[out.length - 1].current = true;
  return out;
}

/** The departments a plant has: its own and the company-wide ones; its own wins over a company one of the same kind. */
export function departmentsOf(all: Department[], plantId: string): Department[] {
  const here = all.filter((d) => !d.hidden && (d.plant_id === plantId || !d.plant_id));
  return here.filter((d) => d.plant_id === plantId || !here.some((o) => o.plant_id === plantId && o.key === d.key));
}

/** Lines belong to Production (docs/departments.md). */
export const lineDepartment = (all: Department[], plantId: string): Department | null =>
  departmentsOf(all, plantId).find((d) => d.key === "production") ?? null;
