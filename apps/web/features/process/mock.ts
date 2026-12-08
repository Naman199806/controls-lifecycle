/** Offline Process tab: synthetic historian data for the demo "Cap press" (the capper on the shared demo line,
 *  ../demo: cap torque drifts up on the night it jams), same shapes as the API. DEMO ONLY: the small SPC here imitates rules.spc so mock mode has something to show;
 *  with an API configured every status and flag comes from the server's rules.spc. */
import { ApiError } from "../../lib/api/client";
import { DEMO_DRIFT, DEMO_MACHINES } from "../demo";
import { RULE_LABEL } from "./logic";
import type {
  ChartFlag, ChartSpecEvent, EventPage, ProcessChart, ProcessEvent, ProcessImportResult, ProcessParameter, ProcessStatus,
  SpecImportResult, SpecInput,
} from "./types";

const NELSON = "Nelson, L. S. (1984), 'The Shewhart Control Chart - Tests for Special Causes', Journal of Quality Technology 16(4), 237-239";
const RULES: Record<string, { title: string; description: string; source: string }> = {
  nelson_1: { title: "Point beyond a control limit", description: "One sample more than 3 sigma from the centre line.", source: `${NELSON}, test 1; Western Electric Co. (1956), Statistical Quality Control Handbook, rule 1` },
  nelson_2: { title: "Run on one side of the centre line", description: "Nine samples in a row on the same side of the centre line.", source: `${NELSON}, test 2` },
  nelson_3: { title: "Trend", description: "Six samples in a row steadily increasing or steadily decreasing.", source: `${NELSON}, test 3` },
};
const LIMIT_SOURCE = "Montgomery, D. C., Introduction to Statistical Quality Control, individuals control chart (sigma = average moving range / d2, d2 = 1.128)";
const CAP_SOURCE = "ISO 22514-2 / AIAG Statistical Process Control (SPC) reference manual: Cpk = min(USL - mean, mean - LSL) / (3 sigma within); Ppk uses overall sigma";

interface Series { param: ProcessParameter; ts: string[]; values: number[] }
export interface MockProcessDb { series: Record<string, Series>; byMachine: Record<string, string[]> }

const T0 = Date.parse(DEMO_DRIFT.start);
const CAPPER = DEMO_MACHINES.capper.id;
/** Deterministic noise in [-1, 1] (a small LCG), so the demo looks like sensor data and never changes. */
function noise(seed: number): (i: number) => number {
  const vals: number[] = [];
  let s = seed;
  for (let i = 0; i < 400; i++) { s = (s * 1103515245 + 12345) % 2147483648; vals.push((s / 2147483648) * 2 - 1); }
  return (i) => vals[i % vals.length];
}

function blank(id: string, machineId: string, name: string, unit: string | null): ProcessParameter {
  return {
    id, machine_id: machineId, name, unit, target: null, lsl: null, usl: null, spec_source: null, spec_note: null,
    baseline_start: null, baseline_end: null, status: "insufficient_data", flag_count: 0, event_count: 0, cpk: null,
    center: null, ucl: null, lcl: null, sample_count: 0, first_ts: null, last_ts: null, last_value: null, evaluated_at: null,
  };
}

function gen(n: number, f: (i: number) => number): { ts: string[]; values: number[] } {
  const ts: string[] = [], values: number[] = [];
  for (let i = 0; i < n; i++) { ts.push(new Date(T0 + i * DEMO_DRIFT.intervalMinutes * 60_000).toISOString()); values.push(Number(f(i).toFixed(3))); }
  return { ts, values };
}

export function seedProcessDb(seeds: [number, number, number, number] = [3, 6, 10, 12]): MockProcessDb {
  const db: MockProcessDb = { series: {}, byMachine: {} };
  const add = (id: string, name: string, unit: string, spec: Partial<SpecInput>, data: { ts: string[]; values: number[] }) => {
    const param = { ...blank(id, CAPPER, name, unit), lsl: spec.lsl ?? null, usl: spec.usl ?? null, target: spec.target ?? null,
      spec_source: spec.lsl != null || spec.usl != null ? "csv" as const : null, spec_note: spec.lsl != null || spec.usl != null ? "spec file row 2" : null };
    db.series[id] = { param, ...data };
    (db.byMachine[CAPPER] ??= []).push(id);
    evaluate(db, id);
  };
  const [a, b, c, d] = seeds.map(noise);
  const D = DEMO_DRIFT, n = D.samples;
  add(D.parameterId, D.name, D.unit, { lsl: D.lsl, usl: D.usl, target: D.target },
    gen(n, (i) => D.target + D.noise * a(i) + (i >= D.driftFrom ? D.slopePerSample * (i - D.driftFrom) : 0)));
  add("pp-speed", "Spindle speed", "rpm", { lsl: 280, usl: 320, target: 300 }, gen(n, (i) => 300 + 2.5 * b(i)));
  add("pp-hold", "Chuck dwell", "s", { lsl: 0.3, usl: 0.5, target: 0.4 }, gen(n, (i) => 0.4 + 0.01 * c(i)));
  add("pp-cycle", "Cycle time", "s", { usl: 14 }, gen(n, (i) => 12 + 0.2 * d(i) + (i === 231 ? 1.3 : 0)));
  return db;
}

interface Analysis { status: ProcessStatus; limits: ProcessChart["limits"]; flags: ChartFlag[]; events: ChartSpecEvent[]; cpk: number | null; ppk: number | null; note: string }

function analyze(s: Series): Analysis {
  const x = s.values, p = s.param;
  const events: ChartSpecEvent[] = [];
  for (let i = 0; i < x.length; i++) {
    const kind = p.usl != null && x[i] > p.usl ? "above_usl" : p.lsl != null && x[i] < p.lsl ? "below_lsl" : null;
    if (!kind) continue;
    let j = i;
    const out = (v: number) => (kind === "above_usl" ? v > (p.usl as number) : v < (p.lsl as number));
    while (j + 1 < x.length && out(x[j + 1])) j++;
    const run = x.slice(i, j + 1);
    const limit = (kind === "above_usl" ? p.usl : p.lsl) as number;
    events.push({ kind, limit, start_ts: s.ts[i], end_ts: s.ts[j], sample_count: j - i + 1,
      peak: kind === "above_usl" ? Math.max(...run) : Math.min(...run), source: `Spec limit ${kind === "above_usl" ? "USL" : "LSL"} ${limit}${p.unit ? ` ${p.unit}` : ""} (${p.spec_source === "manual" ? "entered by a person" : "spec file"})` });
    i = j;
  }
  const base = x.slice(0, 30);
  if (base.length < 10) return { status: events.length ? "out_of_spec" : "insufficient_data", limits: null, flags: [], events, cpk: null, ppk: null, note: "baseline has too few samples" };
  const center = base.reduce((a, b) => a + b, 0) / base.length;
  const mr = base.slice(1).reduce((a, v, i) => a + Math.abs(v - base[i]), 0) / (base.length - 1);
  const sigma = mr / 1.128;
  const limits = { center, sigma, ucl: center + 3 * sigma, lcl: center - 3 * sigma, method: "individuals_mr", source: LIMIT_SOURCE };
  const spans: [string, number, number, string][] = [];
  const push = (rule: string, a: number, b: number, d: string) => {
    const last = [...spans].reverse().find((sp) => sp[0] === rule && sp[3] === d);
    if (last && a <= last[2] + 1) last[2] = Math.max(last[2], b); else spans.push([rule, a, b, d]);
  };
  let runStart = 0, side = 0, trendStart = 0, trend = 0;
  for (let i = 0; i < x.length; i++) {
    if (x[i] > limits.ucl) push("nelson_1", i, i, "high"); else if (x[i] < limits.lcl) push("nelson_1", i, i, "low");
    const sd = x[i] > center ? 1 : x[i] < center ? -1 : 0;
    if (sd === 0 || sd !== side) { runStart = i; side = sd; }
    if (side && i - runStart + 1 >= 9) push("nelson_2", runStart, i, side > 0 ? "high" : "low");
    if (i > 0) {
      const t = x[i] > x[i - 1] ? 1 : x[i] < x[i - 1] ? -1 : 0;
      if (t === 0 || t !== trend) { trendStart = i - 1; trend = t; }
      if (trend && i - trendStart + 1 >= 6) push("nelson_3", trendStart, i, trend > 0 ? "up" : "down");
    }
  }
  const flags = spans.map(([rule, a, b, d]) => ({ rule_id: rule, ...RULES[rule], direction: d, start_index: a, end_index: b,
    start_ts: s.ts[a], end_ts: s.ts[b], sample_count: b - a + 1 })).sort((f, g) => f.start_index - g.start_index);
  const index = (mean: number, sd: number) => {
    const sides = [p.usl != null ? (p.usl - mean) / (3 * sd) : null, p.lsl != null ? (mean - p.lsl) / (3 * sd) : null].filter((v): v is number => v != null);
    return sides.length && sd > 0 ? Math.min(...sides) : null;
  };
  const mean = x.reduce((acc, v) => acc + v, 0) / x.length;
  const sdAll = Math.sqrt(x.reduce((acc, v) => acc + (v - mean) ** 2, 0) / Math.max(1, x.length - 1));
  return { status: events.length ? "out_of_spec" : flags.length ? "drifting" : "in_control", limits, flags, events,
    cpk: index(center, sigma), ppk: index(mean, sdAll), note: "" };
}

function evaluate(db: MockProcessDb, id: string): Analysis {
  const s = db.series[id];
  const a = analyze(s);
  s.param = { ...s.param, status: a.status, flag_count: a.flags.length, event_count: a.flags.length + a.events.length, cpk: a.cpk,
    center: a.limits?.center ?? null, ucl: a.limits?.ucl ?? null, lcl: a.limits?.lcl ?? null, sample_count: s.values.length,
    first_ts: s.ts[0] ?? null, last_ts: s.ts.at(-1) ?? null, last_value: s.values.at(-1) ?? null, evaluated_at: new Date().toISOString() };
  return a;
}

function find(db: MockProcessDb, id: string): Series {
  const s = db.series[id];
  if (!s) throw new ApiError("STORE_NOT_FOUND", "process parameter not found", 404, null);
  return s;
}

function downsample(values: number[], max: number, keep: Set<number>): number[] {
  if (values.length <= max) return values.map((_, i) => i);
  const out = new Set<number>([0, values.length - 1, ...keep]);
  const buckets = Math.max(1, Math.floor((max - 2) / 2)), size = values.length / buckets;
  for (let b = 0; b < buckets; b++) {
    const lo = Math.floor(b * size), hi = Math.min(values.length, Math.floor((b + 1) * size));
    let mn = lo, mx = lo;
    for (let i = lo; i < hi; i++) { if (values[i] < values[mn]) mn = i; if (values[i] > values[mx]) mx = i; }
    if (hi > lo) { out.add(mn); out.add(mx); }
  }
  return [...out].sort((a, b) => a - b);
}

export const mockProcess = {
  list(db: MockProcessDb, machineId: string): ProcessParameter[] {
    return (db.byMachine[machineId] ?? []).map((id) => ({ ...db.series[id].param }));
  },
  chart(db: MockProcessDb, id: string, maxPoints = 600): ProcessChart {
    const s = find(db, id);
    const a = evaluate(db, id);
    const flagged = new Set<number>();
    for (const f of a.flags) for (let i = f.start_index; i <= f.end_index; i++) flagged.add(i);
    a.events.forEach((e) => { const i0 = s.ts.indexOf(e.start_ts), i1 = s.ts.indexOf(e.end_ts); for (let i = i0; i <= i1; i++) flagged.add(i); });
    const idx = downsample(s.values, maxPoints, flagged);
    const p = s.param;
    return {
      parameter: { ...p }, status: a.status, note: a.note, trust_label: RULE_LABEL, total_samples: s.values.length,
      downsampled: idx.length < s.values.length, points: idx.map((i) => ({ ts: s.ts[i], value: s.values[i], flagged: flagged.has(i) })),
      limits: a.limits, baseline: { start_ts: s.ts[0] ?? null, end_ts: s.ts[Math.min(29, s.ts.length - 1)] ?? null, n: Math.min(30, s.ts.length) },
      spec: p.lsl != null || p.usl != null ? { lsl: p.lsl, usl: p.usl, target: p.target } : null,
      capability: a.cpk != null ? { cp: null, cpk: a.cpk, pp: null, ppk: a.ppk, source: CAP_SOURCE } : null,
      flags: a.flags, flags_truncated: 0, spec_events: a.events,
    };
  },
  events(db: MockProcessDb, machineId: string, parameterId?: string): EventPage {
    const items: ProcessEvent[] = [];
    for (const id of db.byMachine[machineId] ?? []) {
      if (parameterId && id !== parameterId) continue;
      const s = db.series[id], a = analyze(s);
      a.flags.forEach((f, k) => items.push({ id: `${id}-f${k}`, parameter_id: id, parameter_name: s.param.name, unit: s.param.unit, kind: "spc_rule",
        rule_id: f.rule_id, title: f.title, direction: f.direction, start_ts: f.start_ts, end_ts: f.end_ts, sample_count: f.sample_count,
        peak: null, limit_value: null, citation: f.source }));
      a.events.forEach((e, k) => items.push({ id: `${id}-e${k}`, parameter_id: id, parameter_name: s.param.name, unit: s.param.unit, kind: "out_of_spec",
        rule_id: e.kind, title: e.kind === "above_usl" ? "Above USL" : "Below LSL", direction: null, start_ts: e.start_ts, end_ts: e.end_ts,
        sample_count: e.sample_count, peak: e.peak, limit_value: e.limit, citation: e.source }));
    }
    items.sort((a, b) => b.start_ts.localeCompare(a.start_ts));
    return { items, next_cursor: null };
  },
  setSpec(db: MockProcessDb, id: string, spec: SpecInput): ProcessParameter {
    const s = find(db, id);
    const clearing = spec.lsl == null && spec.usl == null && spec.target == null;
    s.param = { ...s.param, lsl: spec.lsl, usl: spec.usl, target: spec.target, unit: spec.unit?.trim() || s.param.unit,
      spec_source: clearing ? null : "manual", spec_note: clearing ? null : spec.note ?? null };
    evaluate(db, id);
    return { ...s.param };
  },
  /** A plain wide CSV (timestamp first, one numeric column per parameter, unit in [brackets]). */
  importCsv(db: MockProcessDb, machineId: string, filename: string, text: string): ProcessImportResult {
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    if (lines.length < 2) throw new ApiError("PARSER_PROCESS_INVALID", "no data rows in file", 422, null);
    const headers = lines[0].split(",").map((h) => h.trim());
    const rejected: ProcessImportResult["rejected"] = [];
    const cols = headers.slice(1).map((h) => { const m = /^(.*?)\s*[[(]([^\])]+)[\])]$/.exec(h); return m ? { name: m[1], unit: m[2] } : { name: h, unit: null }; });
    const data = cols.map(() => ({ ts: [] as string[], values: [] as number[] }));
    lines.slice(1).forEach((line, k) => {
      const cells = line.split(",");
      const t = new Date(cells[0].trim());
      if (Number.isNaN(t.getTime())) { rejected.push({ row: k + 2, column: headers[0], reason: `time is not a date: '${cells[0].trim()}'` }); return; }
      cols.forEach((c, j) => {
        const raw = (cells[j + 1] ?? "").trim();
        if (!raw) return;
        const v = Number(raw);
        if (!Number.isFinite(v)) { rejected.push({ row: k + 2, column: headers[j + 1], reason: `${c.name} is not a number: '${raw}'` }); return; }
        data[j].ts.push(t.toISOString()); data[j].values.push(v);
      });
    });
    const params = cols.map((c, j) => {
      const existing = (db.byMachine[machineId] ?? []).find((id) => db.series[id].param.name === c.name);
      const id = existing ?? `pp-${machineId}-${c.name.toLowerCase().replace(/\W+/g, "-")}`;
      if (!existing) { db.series[id] = { param: blank(id, machineId, c.name, c.unit), ts: [], values: [] }; (db.byMachine[machineId] ??= []).push(id); }
      db.series[id] = { ...db.series[id], ts: data[j].ts, values: data[j].values };
      evaluate(db, id);
      return { ...db.series[id].param };
    });
    return { id: `imp-${Date.now()}`, filename, layout: "wide", total_rows: lines.length - 1,
      imported_samples: data.reduce((a, d) => a + d.values.length, 0), rejected_rows: rejected.length, rejected, parameters: params };
  },
  importSpecs(db: MockProcessDb, machineId: string, text: string): SpecImportResult {
    const lines = text.split(/\r?\n/).filter((l) => l.trim());
    const h = (lines[0] ?? "").split(",").map((x) => x.trim().toLowerCase());
    const at = (k: string[]) => h.findIndex((x) => k.includes(x));
    const [pi, li, ui, ti] = [at(["parameter", "tag", "name"]), at(["lsl", "min", "low"]), at(["usl", "max", "high"]), at(["target", "nominal"])];
    if (pi < 0) throw new ApiError("PARSER_PROCESS_INVALID", "no parameter column in the spec file", 422, null);
    const out: SpecImportResult = { applied: [], rejected: [] };
    lines.slice(1).forEach((line, k) => {
      const c = line.split(",").map((x) => x.trim());
      const id = (db.byMachine[machineId] ?? []).find((pid) => db.series[pid].param.name === c[pi]);
      const n = (i: number) => (i >= 0 && c[i] ? Number(c[i]) : null);
      const spec = { lsl: n(li), usl: n(ui), target: n(ti) };
      if (!id) { out.rejected.push({ row: k + 2, reason: `no parameter named '${c[pi]}' on this machine yet` }); return; }
      if (spec.lsl != null && spec.usl != null && !(spec.lsl < spec.usl)) { out.rejected.push({ row: k + 2, reason: "LSL must be below USL" }); return; }
      const p = mockProcess.setSpec(db, id, spec);
      db.series[id].param = { ...p, spec_source: "csv", spec_note: `spec file row ${k + 2}` };
      out.applied.push({ ...db.series[id].param });
    });
    return out;
  },
};
