/** Pure helpers for the line simulation screen (unit-tested). No numbers are computed here beyond formatting and
 *  layout: OEE, ranges and recovered minutes come from rules.line_sim on the API. */
import type { CalibrationStatus, Change, ChangeKind, LineModel, SimRun, Stat, StationStats } from "./types";

export function pct(v: number | null | undefined, digits = 1): string {
  return v == null || !Number.isFinite(v) ? "n/a" : `${(v * 100).toFixed(digits)}%`;
}

export function signed(v: number, digits = 1): string {
  const r = Number(v.toFixed(digits));
  if (r === 0) return (0).toFixed(digits);
  return r > 0 ? `+${r.toFixed(digits)}` : r.toFixed(digits);
}

/** "+0.2 to +1.1" (P10 to P90); one value when they match. */
export function rangeText(s: Stat, digits = 1, unit = ""): string {
  const lo = signed(s.p10, digits);
  const hi = signed(s.p90, digits);
  return (lo === hi ? lo : `${lo} to ${hi}`) + unit;
}

export function minutesRange(s: Stat): string {
  const f = (v: number) => Math.max(0, Math.round(v)).toLocaleString("en-US");
  return f(s.p10) === f(s.p90) ? `${f(s.p10)} min` : `${f(s.p10)} to ${f(s.p90)} min`;
}

export const CALIBRATION_LABEL: Record<CalibrationStatus | "unchecked", string> = {
  calibrated: "Calibrated",
  not_calibrated: "Not calibrated",
  no_data: "No actual OEE to check",
  unchecked: "Not checked yet",
};

export function calibrationTone(status: CalibrationStatus | null): "success" | "danger" | "info" | "neutral" {
  if (status === "calibrated") return "success";
  if (status === "not_calibrated") return "danger";
  if (status === "no_data") return "info";
  return "neutral";
}

export const CHANGE_KINDS: { kind: ChangeKind; label: string }[] = [
  { kind: "reduce_stop", label: "Fewer stops" },
  { kind: "cycle", label: "Faster cycle" },
  { kind: "buffer", label: "Bigger buffer" },
  { kind: "add_machine", label: "Second machine" },
  { kind: "scrap", label: "Less scrap" },
];

function stationName(model: LineModel, key?: string | null): string {
  return model.stations.find((s) => s.key === key)?.name ?? key ?? "?";
}

export function bufferName(model: LineModel, i: number): string {
  const a = model.stations[i]?.name ?? `Station ${i + 1}`;
  const b = model.stations[i + 1]?.name ?? `Station ${i + 2}`;
  return `${a} → ${b}`;
}

/** Plain words for one change, for the list under a run. */
export function changeText(c: Change, model: LineModel): string {
  if (c.label) return c.label;
  const st = stationName(model, c.station);
  switch (c.kind) {
    case "reduce_stop": {
      const what = c.reason_code ? `${c.reason_code} stops` : "all stops";
      const how = c.target === "duration" ? "shorter" : "fewer";
      return `${st}: ${Math.round((c.reduction ?? 0) * 100)}% ${how} ${what}`;
    }
    case "cycle": return `${st}: cycle ${c.cycle_seconds ?? "?"} s`;
    case "buffer": return `Buffer ${bufferName(model, c.buffer_index ?? 0)}: ${c.capacity ?? "?"} parts`;
    case "add_machine": return `${st}: +${c.count ?? 1} machine${(c.count ?? 1) > 1 ? "s" : ""}`;
    case "scrap": return `${st}: scrap ${pct(c.scrap_rate ?? 0)}`;
  }
}

export interface ChangeForm {
  kind: ChangeKind;
  station: string;
  reason: string;            // "" = every reason
  percent: string;           // reduce_stop: 0..100
  target: "frequency" | "duration";
  cycle: string;
  bufferIndex: string;
  capacity: string;
  count: string;
  scrapPercent: string;
}

export function emptyForm(model: LineModel): ChangeForm {
  return { kind: "reduce_stop", station: model.stations[0]?.key ?? "", reason: "", percent: "50",
    target: "frequency", cycle: "", bufferIndex: "0", capacity: "", count: "1", scrapPercent: "" };
}

const num = (s: string) => (s.trim() === "" ? NaN : Number(s));

/** A change from the form, or the reason it cannot be one. The API validates again. */
export function formToChange(f: ChangeForm, model: LineModel): Change | string {
  const station = model.stations.find((s) => s.key === f.station);
  if (f.kind !== "buffer" && !station) return "Pick a station";
  switch (f.kind) {
    case "reduce_stop": {
      const p = num(f.percent);
      if (!(p >= 0 && p <= 100)) return "Reduction must be 0 to 100%";
      if (!station!.stops.length) return `${station!.name} has no stops in the model`;
      return { kind: "reduce_stop", station: f.station, reason_code: f.reason || null, reduction: p / 100,
        target: f.target };
    }
    case "cycle": {
      const c = num(f.cycle);
      if (!(c > 0)) return "Cycle time must be above 0 s";
      return { kind: "cycle", station: f.station, cycle_seconds: c };
    }
    case "buffer": {
      const i = num(f.bufferIndex);
      const cap = num(f.capacity);
      if (!(Number.isInteger(i) && i >= 0 && i < model.buffers.length)) return "Pick a buffer";
      if (!(Number.isInteger(cap) && cap >= 0)) return "Capacity must be a whole number of parts";
      return { kind: "buffer", buffer_index: i, capacity: cap };
    }
    case "add_machine": {
      const n = num(f.count);
      if (!(Number.isInteger(n) && n >= 1 && n <= 5)) return "Add 1 to 5 machines";
      return { kind: "add_machine", station: f.station, count: n };
    }
    case "scrap": {
      const s = num(f.scrapPercent);
      if (!(s >= 0 && s < 100)) return "Scrap must be 0 to under 100%";
      return { kind: "scrap", station: f.station, scrap_rate: s / 100 };
    }
  }
}

/** Checks the editor runs before saving (the API checks the same and more). */
export function modelProblems(m: LineModel): string[] {
  const out: string[] = [];
  if (!m.stations.length) out.push("The line needs at least one station");
  if (m.buffers.length !== Math.max(0, m.stations.length - 1)) out.push("One buffer size between each pair of stations");
  m.buffers.forEach((b, i) => {
    if (!Number.isInteger(b) || b < 0) out.push(`Buffer ${bufferName(m, i)}: a whole number of parts, 0 or more`);
  });
  for (const s of m.stations) {
    if (!(s.cycle_seconds > 0)) out.push(`${s.name}: cycle time must be above 0 s`);
    if (!(Number.isInteger(s.parallel) && s.parallel >= 1 && s.parallel <= 20)) out.push(`${s.name}: 1 to 20 machines`);
    if (!(s.scrap_rate >= 0 && s.scrap_rate < 1)) out.push(`${s.name}: scrap from 0 to under 100%`);
  }
  return out;
}

/** Move a station up or down the machine order. Buffers stay where they are (between positions). */
export function moveStation(m: LineModel, index: number, dir: -1 | 1): LineModel {
  const j = index + dir;
  if (j < 0 || j >= m.stations.length) return m;
  const stations = [...m.stations];
  [stations[index], stations[j]] = [stations[j], stations[index]];
  return { ...m, stations };
}

export interface StationBar { key: string; name: string; working: number; down: number; starved: number; blocked: number;
  bottleneck: boolean }

/** Shares of time per station for the stacked bars (working = active minus down). */
export function stationBars(stations: StationStats[], bottleneckKey: string): StationBar[] {
  return stations.map((s) => {
    const down = clamp01(s.down);
    const starved = clamp01(s.starved);
    const blocked = clamp01(s.blocked);
    return { key: s.key, name: s.name, down, starved, blocked, working: clamp01(1 - down - starved - blocked),
      bottleneck: s.key === bottleneckKey };
  });
}

function clamp01(v: number): number {
  return Math.min(1, Math.max(0, Number.isFinite(v) ? v : 0));
}

/** Where P10, P50 and P90 sit on a 0-100% track spanning [lo, hi]. */
export function rangePositions(s: Stat, lo: number, hi: number): { left: number; mid: number; right: number } {
  const span = hi - lo || 1;
  const at = (v: number) => Math.round(clamp01((v - lo) / span) * 1000) / 10;
  return { left: at(s.p10), mid: at(s.p50), right: at(s.p90) };
}

/** A shared axis for the before / after OEE ranges, padded and rounded to whole percent. */
export function oeeAxis(...stats: Stat[]): [number, number] {
  const lo = Math.min(...stats.map((s) => s.p10));
  const hi = Math.max(...stats.map((s) => s.p90));
  const pad = Math.max(0.01, (hi - lo) * 0.25);
  return [Math.max(0, Math.floor((lo - pad) * 100) / 100), Math.min(1, Math.ceil((hi + pad) * 100) / 100)];
}

export function runTitle(r: SimRun): string {
  if (r.kind === "calibration") return "Calibration";
  return r.label || "What-if";
}

/** Text to read the result aloud in a meeting: from the engine's outputs only. */
export function headline(r: SimRun): string | null {
  const res = r.result;
  if (!res) return null;
  return `OEE ${pct(res.baseline.oee.p50)} → ${pct(res.scenario.oee.p50)}`;
}
