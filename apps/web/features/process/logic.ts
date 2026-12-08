/** Pure helpers for the Process tab. Display only: every flag and status comes from the API's
 *  rules.spc (deterministic, cited); nothing here decides whether a process is in control. */
import type { ProcessParameter, ProcessStatus, SpecInput } from "./types";

export const RULE_LABEL = "Rule verdict";
export const AI_LABEL = "AI suggestion · needs review";
export const MAX_FILE_BYTES = 20 * 1024 * 1024;

export const STATUS: Record<ProcessStatus, { label: string; tone: "danger" | "accent" | "success" | "neutral"; rank: number }> = {
  out_of_spec: { label: "Out of spec", tone: "danger", rank: 0 },
  drifting: { label: "Drifting", tone: "accent", rank: 1 },
  insufficient_data: { label: "Not enough data", tone: "neutral", rank: 2 },
  in_control: { label: "In control", tone: "success", rank: 3 },
};

export function statusOf(s: string): { label: string; tone: "danger" | "accent" | "success" | "neutral"; rank: number } {
  return STATUS[s as ProcessStatus] ?? { label: s, tone: "neutral", rank: 9 };
}

/** Problems first (out of spec, then drifting), then by name. */
export function sortParameters(ps: ProcessParameter[]): ProcessParameter[] {
  return [...ps].sort((a, b) => statusOf(a.status).rank - statusOf(b.status).rank || a.name.localeCompare(b.name));
}

export function counts(ps: ProcessParameter[]) {
  const by = (s: ProcessStatus) => ps.filter((p) => p.status === s).length;
  return { total: ps.length, outOfSpec: by("out_of_spec"), drifting: by("drifting"), inControl: by("in_control"), noData: by("insufficient_data") };
}

export function fmtNum(v: number | null | undefined, digits = 3): string {
  if (v == null || !Number.isFinite(v)) return "—";
  return Number(v.toPrecision(digits + 2)).toLocaleString("en-US", { maximumFractionDigits: digits });
}

export function withUnit(v: number | null | undefined, unit: string | null | undefined): string {
  const n = fmtNum(v);
  return n === "—" || !unit ? n : `${n} ${unit}`;
}

export function specText(p: Pick<ProcessParameter, "lsl" | "usl" | "unit">): string {
  if (p.lsl == null && p.usl == null) return "No spec limits";
  if (p.lsl != null && p.usl != null) return `${fmtNum(p.lsl)} to ${withUnit(p.usl, p.unit)}`;
  return p.lsl != null ? `≥ ${withUnit(p.lsl, p.unit)}` : `≤ ${withUnit(p.usl, p.unit)}`;
}

export function fileProblem(f: { name: string; size: number }): string | null {
  if (!/\.(csv|txt)$/i.test(f.name)) return "Choose a .csv export.";
  if (f.size === 0) return "The file is empty.";
  if (f.size > MAX_FILE_BYTES) return "Files up to 20 MB. Split larger exports by date.";
  return null;
}

function num(s: string): number | null | "bad" {
  const t = s.trim();
  if (!t) return null;
  const v = Number(t.replace(",", "."));
  return Number.isFinite(v) ? v : "bad";
}

/** Parse the spec form. Returns the input or a plain-words problem. Mirrors the API's check. */
export function parseSpec(lsl: string, usl: string, target: string): SpecInput | string {
  const l = num(lsl), u = num(usl), t = num(target);
  if (l === "bad" || u === "bad" || t === "bad") return "Limits must be numbers.";
  if (l == null && u == null && t == null) return { lsl: null, usl: null, target: null };
  if (l == null && u == null) return "Give at least one of LSL or USL.";
  if (l != null && u != null && !(l < u)) return "LSL must be below USL.";
  if (t != null && ((l != null && t < l) || (u != null && t > u))) return "Target must sit between the limits.";
  return { lsl: l, usl: u, target: t };
}

export function fmtTime(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" }) + " UTC";
}

export function fmtSpan(a: string, b: string): string {
  return a === b ? fmtTime(a) : `${fmtTime(a)} – ${fmtTime(b)}`;
}

export interface Scale { min: number; max: number; ticks: number[] }

/** A y-domain that shows the data, control limits and spec limits, with round tick steps. */
export function yScale(values: number[], lines: (number | null | undefined)[]): Scale {
  const all = [...values, ...lines.filter((v): v is number => v != null && Number.isFinite(v))];
  if (all.length === 0) return { min: 0, max: 1, ticks: [0, 0.5, 1] };
  let lo = Math.min(...all), hi = Math.max(...all);
  if (lo === hi) { lo -= 1; hi += 1; }
  const raw = (hi - lo) / 5;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? 10 * mag;
  const min = Math.floor(lo / step) * step, max = Math.ceil(hi / step) * step;
  const ticks: number[] = [];
  for (let v = min; v <= max + step / 2; v += step) ticks.push(Number(v.toPrecision(12)));
  return { min, max, ticks };
}

/** Index of the point nearest to x (0..1 across the plot), for the hover crosshair. */
export function nearestIndex(times: number[], frac: number): number {
  if (times.length === 0) return -1;
  const t0 = times[0], t1 = times[times.length - 1];
  const target = t0 + Math.min(1, Math.max(0, frac)) * (t1 - t0);
  let lo = 0, hi = times.length - 1;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (times[mid] < target) lo = mid + 1; else hi = mid; }
  return lo > 0 && target - times[lo - 1] < times[lo] - target ? lo - 1 : lo;
}

export function importSummary(r: { imported_samples: number; parameters: unknown[]; rejected_rows: number; layout: string }): string {
  const rej = r.rejected_rows ? `, ${r.rejected_rows} cell${r.rejected_rows === 1 ? "" : "s"} rejected` : "";
  return `${r.imported_samples.toLocaleString("en-US")} samples of ${r.parameters.length} parameter${r.parameters.length === 1 ? "" : "s"} imported (${r.layout} layout)${rej}.`;
}
