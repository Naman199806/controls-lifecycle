/** Pure helpers for the live line view (unit-tested in logic.test.ts). */
import type { LiveMachine, LivePoint, LiveState } from "./types";

export const POLL_MS = 10_000;

/** Colour + text + a shape glyph per state: colour is never the only signal. */
export const STATE_STYLE: Record<LiveState, { label: string; glyph: string; tile: string; pill: string; dot: string }> = {
  running: { label: "Running", glyph: "▶", tile: "border-l-success", pill: "bg-success-soft text-success", dot: "bg-success" },
  stopped: { label: "Stopped", glyph: "■", tile: "border-l-status-eol", pill: "bg-status-eol-soft text-status-eol", dot: "bg-status-eol" },
  faulted: { label: "Faulted", glyph: "✕", tile: "border-l-danger", pill: "bg-danger-soft text-danger", dot: "bg-danger" },
  idle: { label: "Idle", glyph: "‖", tile: "border-l-info", pill: "bg-info-soft text-info", dot: "bg-info" },
  unknown: { label: "No live data", glyph: "?", tile: "border-l-line-strong", pill: "bg-status-unknown-soft text-status-unknown", dot: "bg-status-unknown" },
};

/** Problems first, then idle, running and machines without data; name breaks ties. */
const ORDER: Record<LiveState, number> = { faulted: 0, stopped: 1, idle: 2, running: 3, unknown: 4 };
export function sortMachines(ms: LiveMachine[]): LiveMachine[] {
  return [...ms].sort((a, b) => ORDER[a.state] - ORDER[b.state] || a.name.localeCompare(b.name));
}

export function formatDuration(seconds: number | null): string {
  if (seconds == null || seconds < 0) return "—";
  if (seconds < 60) return `${Math.floor(seconds)} s`;
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return m % 60 ? `${h} h ${m % 60} min` : `${h} h`;
  return `${Math.floor(h / 24)} d ${h % 24} h`;
}

export function formatPct(v: number | null): string {
  return v == null ? "—" : `${(v * 100).toFixed(1)}%`;
}

export function formatValue(v: number | null, unit: string | null): string {
  if (v == null) return "—";
  const abs = Math.abs(v);
  const s = abs >= 1000 ? v.toFixed(0) : abs >= 100 ? v.toFixed(1) : v.toFixed(2).replace(/\.?0+$/, "");
  return unit ? `${s} ${unit}` : s;
}

/** Seconds in the current state, advanced locally between polls so the counter keeps moving. */
export function liveDuration(m: LiveMachine, asOf: string, nowMs: number): number | null {
  if (m.duration_seconds == null) return null;
  const drift = Math.max(0, (nowMs - Date.parse(asOf)) / 1000);
  return m.duration_seconds + Math.min(drift, 60);
}

export function lastSeenText(lastSeen: string | null, asOf: string): string {
  if (!lastSeen) return "No data received yet";
  const s = Math.max(0, (Date.parse(asOf) - Date.parse(lastSeen)) / 1000);
  return s < 60 ? "Last data just now" : `Last data ${formatDuration(s)} ago`;
}

/** SVG polyline points for a sparkline inside a w x h box (with 2px padding). */
export function sparkline(points: LivePoint[], w: number, h: number): string {
  if (points.length === 0) return "";
  const vals = points.map((p) => p.value);
  const lo = Math.min(...vals), hi = Math.max(...vals);
  const span = hi - lo || 1;
  const pad = 2;
  const step = points.length > 1 ? (w - 2 * pad) / (points.length - 1) : 0;
  return vals.map((v, i) => {
    const x = points.length > 1 ? pad + i * step : w / 2;
    const y = hi === lo ? h / 2 : pad + (1 - (v - lo) / span) * (h - 2 * pad);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
}

export function trendWord(points: LivePoint[]): "rising" | "falling" | "steady" | null {
  if (points.length < 2) return null;
  const first = points[0].value, last = points[points.length - 1].value;
  const span = Math.max(...points.map((p) => p.value)) - Math.min(...points.map((p) => p.value));
  if (span === 0 || Math.abs(last - first) < span * 0.25) return "steady";
  return last > first ? "rising" : "falling";
}

/** Local midnight of the viewer's day, as an ISO string (the API's "today" starts here). */
export function localDayStart(now = new Date()): string {
  const d = new Date(now);
  d.setHours(0, 0, 0, 0);
  return d.toISOString();
}
