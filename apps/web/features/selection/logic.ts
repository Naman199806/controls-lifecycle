/** Pure helpers for the Select page: form <-> requirement, labels, check grouping. Unit-tested. */
import type { FieldProposal, PartResult, Requirement, RequirementField, RequirementProposal, SelectionOptions, SpecCheck } from "./types";

export type OptionKey = "sensing" | "outputs" | "connectors" | "ip_ratings" | "mountings" | "supply_types";

export interface FieldMeta {
  name: RequirementField;
  label: string;
  kind: "select" | "number" | "bool";
  unit?: string;
  options?: OptionKey;
  hint?: string;
}

/** Form order. Grouped as the engineer thinks: what, how far and fast, electrics, environment, fitting. */
export const FIELDS: FieldMeta[] = [
  { name: "sensing", label: "Sensing principle", kind: "select", options: "sensing" },
  { name: "clear_objects", label: "Clear objects", kind: "bool", hint: "PET, glass, film" },
  { name: "sensing_range_mm", label: "Sensing distance", kind: "number", unit: "mm" },
  { name: "object_speed_m_s", label: "Object speed", kind: "number", unit: "m/s" },
  { name: "object_gap_mm", label: "Gap between objects", kind: "number", unit: "mm" },
  { name: "max_response_ms", label: "Max response time", kind: "number", unit: "ms", hint: "Worked out from speed and gap when blank" },
  { name: "output", label: "Output", kind: "select", options: "outputs" },
  { name: "supply_v", label: "Supply voltage", kind: "number", unit: "V" },
  { name: "supply_type", label: "Supply type", kind: "select", options: "supply_types" },
  { name: "connector", label: "Connector", kind: "select", options: "connectors" },
  { name: "ip_rating", label: "IP rating", kind: "select", options: "ip_ratings" },
  { name: "washdown", label: "Washdown", kind: "bool", hint: "Needs IP69K" },
  { name: "ambient_min_c", label: "Ambient min", kind: "number", unit: "°C" },
  { name: "ambient_max_c", label: "Ambient max", kind: "number", unit: "°C" },
  { name: "mounting", label: "Mounting", kind: "select", options: "mountings" },
];

export type RequirementForm = Record<RequirementField, string>;

export function emptyForm(): RequirementForm {
  return Object.fromEntries(FIELDS.map((f) => [f.name, ""])) as RequirementForm;
}

export function formFromRequirement(req: Requirement): RequirementForm {
  const form = emptyForm();
  for (const f of FIELDS) {
    const v = req[f.name];
    if (v === null || v === undefined || v === false) continue;
    form[f.name] = f.kind === "bool" ? (v ? "yes" : "") : String(v);
  }
  return form;
}

export function requirementFromForm(form: RequirementForm): { requirement: Requirement; errors: Partial<Record<RequirementField, string>> } {
  const requirement: Record<string, unknown> = {};
  const errors: Partial<Record<RequirementField, string>> = {};
  for (const f of FIELDS) {
    const raw = (form[f.name] ?? "").trim();
    if (!raw) continue;
    if (f.kind === "bool") requirement[f.name] = raw === "yes";
    else if (f.kind === "number") {
      const n = Number(raw.replace(",", "."));
      if (!Number.isFinite(n)) errors[f.name] = "Enter a number";
      else if (n <= 0 && !f.name.startsWith("ambient")) errors[f.name] = "Must be above zero";
      else requirement[f.name] = n;
    } else requirement[f.name] = raw;
  }
  const lo = requirement.ambient_min_c as number | undefined;
  const hi = requirement.ambient_max_c as number | undefined;
  if (lo !== undefined && hi !== undefined && lo > hi) errors.ambient_min_c = "Above the max";
  return { requirement: requirement as Requirement, errors };
}

export function isEmptyRequirement(req: Requirement): boolean {
  return Object.values(req).every((v) => v === null || v === undefined || v === false);
}

/** Display only (the rule decides): half the time the gap takes to pass. mm / (m/s) = ms. */
export function derivedResponseMs(speed: number | null | undefined, gap: number | null | undefined): number | null {
  if (!speed || !gap || speed <= 0 || gap <= 0) return null;
  return Math.round((gap / speed / 2) * 1000) / 1000;
}

const LABELS: Record<string, string> = {
  pnp: "PNP", npn: "NPN", push_pull: "Push-pull", io_link: "IO-Link", analog_current: "4-20 mA", analog_voltage: "0-10 V",
  relay: "Relay", m8: "M8 (any)", m12: "M12 (any)", m8_3: "M8 3-pin", m8_4: "M8 4-pin", m12_4: "M12 4-pin",
  m12_5: "M12 5-pin", cable: "Cable", photoelectric: "Photoelectric (any)", inductive: "Inductive", capacitive: "Capacitive",
  ultrasonic: "Ultrasonic", laser_distance: "Laser distance (any)", diffuse: "Diffuse", background_suppression: "Background suppression",
  retroreflective: "Retroreflective", retroreflective_clear: "Retroreflective, clear objects", through_beam: "Through-beam",
  time_of_flight: "Time of flight", m8_barrel: "M8 barrel", m12_barrel: "M12 barrel", m18_barrel: "M18 barrel",
  m30_barrel: "M30 barrel", rectangular_small: "Rectangular, small", rectangular_medium: "Rectangular, medium",
  DC: "DC", AC: "AC",
};

export function optionLabel(v: string): string {
  return LABELS[v] ?? v.replace(/_/g, " ");
}

export function optionsFor(opts: SelectionOptions | null, key: OptionKey): string[] {
  return opts ? [...new Set(opts[key])] : [];
}

export function quotesByField(p: RequirementProposal | null): Partial<Record<string, FieldProposal>> {
  const out: Partial<Record<string, FieldProposal>> = {};
  for (const f of p?.fields ?? []) out[f.name] = f;
  return out;
}

export function fieldLabel(name: string): string {
  return FIELDS.find((f) => f.name === name)?.label ?? name.replace(/_/g, " ");
}

export function splitChecks(checks: SpecCheck[]): { hard: SpecCheck[]; soft: SpecCheck[] } {
  return { hard: checks.filter((c) => c.kind === "hard"), soft: checks.filter((c) => c.kind === "soft") };
}

export function leadTimeText(days: number | null | undefined): string {
  if (days === null || days === undefined) return "Lead time not known";
  return days === 0 ? "In stock at distributor" : `${days} day${days === 1 ? "" : "s"} lead time`;
}

export function shelfText(p: Pick<PartResult, "on_shelf_qty" | "shelf_locations">): string | null {
  if (!p.on_shelf_qty) return null;
  return `${p.on_shelf_qty} on your shelf${p.shelf_locations.length ? ` · ${p.shelf_locations.join(", ")}` : ""}`;
}

export function isUrl(s: string): boolean {
  return /^https?:\/\//.test(s);
}

export function aiStatusText(s: RequirementProposal["ai_status"]): string {
  return s === "used" ? "Read by AI, gaps filled by fixed keyword rules"
    : s === "failed" ? "AI unavailable: read by fixed keyword rules only"
    : "No AI provider: read by fixed keyword rules only";
}

export function scorePercent(p: Pick<PartResult, "score" | "max_score">): number {
  return p.max_score > 0 ? Math.round((p.score / p.max_score) * 100) : 0;
}
