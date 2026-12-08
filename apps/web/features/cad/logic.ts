/** Pure helpers for the CAD page (unit-tested). The checks themselves run on the API: never here. */
import type { Check, CadPart, MaterialOption, ParamError, ParamSpec, Params, Scalar, Template } from "./types";

/** Parameters with every default filled in, then the given values on top. */
export function withDefaults(t: Template, values: Params = {}): Params {
  const out: Params = {};
  for (const p of t.params) out[p.name] = values[p.name] ?? p.default;
  return out;
}

/** "mm" -> "mm", "deg" -> "°", "pcs" -> "pcs". */
export function unitLabel(unit: ParamSpec["unit"]): string {
  return unit === "deg" ? "°" : unit;
}

export function rangeHint(p: ParamSpec): string {
  if (p.kind === "choice") return p.help;
  const u = unitLabel(p.unit);
  const range = `${p.min ?? ""}–${p.max ?? ""}${u ? ` ${u}` : ""}`;
  return p.help ? `${range} · ${p.help}` : range;
}

/** Browser-side type and range check so the form can say what is wrong before asking the API.
 *  Same limits as the API (from the template spec); the API stays the authority. */
export function fieldError(p: ParamSpec, raw: Scalar | undefined): string | null {
  if (raw === undefined || raw === "") return "Required";
  if (p.kind === "choice") return p.choices.includes(String(raw)) ? null : `Pick one of ${p.choices.join(", ")}`;
  const n = typeof raw === "number" ? raw : Number(raw);
  if (!Number.isFinite(n)) return "Enter a number";
  if (p.kind === "integer" && !Number.isInteger(n)) return "Enter a whole number";
  const u = unitLabel(p.unit);
  if (p.min != null && n < p.min) return `At least ${p.min}${u ? ` ${u}` : ""}`;
  if (p.max != null && n > p.max) return `At most ${p.max}${u ? ` ${u}` : ""}`;
  return null;
}

export function formErrors(t: Template, values: Params): Record<string, string> {
  const out: Record<string, string> = {};
  for (const p of t.params) {
    const e = fieldError(p, values[p.name]);
    if (e) out[p.name] = e;
  }
  return out;
}

/** Numbers typed in inputs arrive as strings: send numbers for number fields. */
export function normalize(t: Template, values: Params): Params {
  const out: Params = {};
  for (const p of t.params) {
    const v = values[p.name];
    if (v === undefined || v === "") continue;
    out[p.name] = p.kind === "choice" ? String(v) : Number(v);
  }
  return out;
}

/** Materials the chosen process can make (the API refuses the rest with CAD-MAT-1). */
export function materialsFor(t: Template, process: Scalar | undefined): MaterialOption[] {
  return t.materials.filter((m) => !process || m.processes.includes(String(process)));
}

export function failed(checks: Check[]): Check[] {
  return checks.filter((c) => c.status === "fail");
}

export function sameParams(a: Params, b: Params): boolean {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  for (const k of keys) if (String(a[k] ?? "") !== String(b[k] ?? "")) return false;
  return true;
}

export function paramErrorsFrom(details: unknown): Record<string, string> {
  const errs = (details as { errors?: ParamError[] } | null)?.errors ?? [];
  return Object.fromEntries(errs.map((e) => [e.param, e.message]));
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

export type PartTone = "success" | "danger" | "info" | "neutral";

/** One status line for lists: approved, blocked by checks, building, needs a build, ready to approve. */
export function partStatus(p: CadPart): { label: string; tone: PartTone } {
  if (p.status === "approved") return { label: "Approved", tone: "success" };
  if (!p.checks_passed) return { label: `${failed(p.checks).length} check${failed(p.checks).length === 1 ? "" : "s"} failed`, tone: "danger" };
  if (p.build.state === "queued") return { label: "Building files", tone: "info" };
  if (p.build.state === "failed") return { label: "Build failed", tone: "danger" };
  if (p.can_approve) return { label: "Ready to approve", tone: "info" };
  return { label: "Draft · build files", tone: "neutral" };
}

export const FILE_LABELS: Record<string, string> = {
  step: "STEP (CAD)", stl: "STL (print / mesh)", pdf: "PDF drawing", glb: "GLB (3D preview)",
};

/** `/cad?machine=<id>` (the machine hub's "Parts (CAD)" tab): only that machine's parts. */
export function forMachine<T extends { machine_id: string | null }>(items: T[], machineId: string | null): T[] {
  return machineId ? items.filter((p) => p.machine_id === machineId) : items;
}
