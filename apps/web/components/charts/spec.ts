/** What every chart in the kit is given, plus the pure rules around it: tooltip words, the "show as table" view,
 *  event markers and where they sit. Charts take values from the 224 and 236 sources; nothing here computes a KPI. */
import { formatMetric } from "../../features/metric-source/format";
import { statusLabel, statusOf, type MetricStatus } from "../../features/metric-source/reading";
import { ANNOTATION, type AnnotationKind } from "../../features/chart-theme/theme";

export interface ChartPoint {
  key: string;
  /** What the axis and table call this point: "Mon 4", "Changeover", a machine's name. */
  label: string;
  value: number | null;
  /** Instant in ms (UTC), for time charts. Absent for category charts. */
  t?: number;
  status?: MetricStatus;
  /** Where a click goes (stop list, ticket list). */
  href?: string;
  /** Extra words for the tooltip, e.g. "4 stops". */
  note?: string;
  /** A goal or cap for this one point (a budget per year); the chart-wide goal is `ChartMeta.goal`. */
  goal?: number | null;
  /** When the caller already knows the point is worse (over budget), the warning colour is used. */
  worse?: boolean;
}

export interface ChartSeries {
  key: string;
  label: string;
  points: ChartPoint[];
  /** Drawn dashed and muted: the comparison (plant against their lines). */
  reference?: boolean;
}

export interface ChartMeta {
  /** KPI key from the 224 library: gives the unit and which direction is "worse". */
  kpi?: string;
  /** Unit when there is no KPI (`min`, `%`, `stops`, `cost`). */
  unit: string;
  goal?: number | null;
  goalLabel?: string;
}

export const pointText = (p: ChartPoint, unit: string): string => {
  const state = statusOf(p.value, p.status);
  const base = `${p.label}: ${formatMetric(p.value, unit)}`;
  const parts = [base, p.note, state === "live" || p.value == null ? null : statusLabel(state)].filter(Boolean);
  return parts.join(" · ");
};

export interface TableView { columns: string[]; rows: string[][] }

/** The table behind a chart, which is also what a screen reader gets: one row per point, one column per series,
 *  every number written with the same formatter the tooltip uses. */
export function toTable(series: ChartSeries[], unit: string, firstColumn = "Period"): TableView {
  const labels: string[] = [];
  for (const s of series) for (const p of s.points) if (!labels.includes(p.key)) labels.push(p.key);
  const name = new Map<string, string>();
  for (const s of series) for (const p of s.points) if (!name.has(p.key)) name.set(p.key, p.label);
  return {
    columns: [firstColumn, ...series.map((s) => s.label)],
    rows: labels.map((k) => [name.get(k) ?? k, ...series.map((s) => {
      const p = s.points.find((q) => q.key === k);
      return p ? formatMetric(p.value, unit) : formatMetric(null, unit);
    })]),
  };
}

export interface ChartEvent { key: string; kind: AnnotationKind; t: number; label: string; href?: string }

export interface PlacedEvent extends ChartEvent { x: number; lane: number }

/** Where event markers sit on a time axis: inside the plot only, in time order, and stacked into lanes so two
 *  close markers never print on top of each other. */
export function placeEvents(events: ChartEvent[], x: (t: number) => number, width: number, gap = 14, lanes = 3): PlacedEvent[] {
  const placed: PlacedEvent[] = [];
  const laneEnd: number[] = Array(lanes).fill(-Infinity);
  for (const e of [...events].sort((a, b) => a.t - b.t)) {
    const px = x(e.t);
    if (!Number.isFinite(px) || px < 0 || px > width) continue;
    let lane = laneEnd.findIndex((end) => px - end >= gap);
    if (lane < 0) lane = laneEnd.indexOf(Math.min(...laneEnd)); // crowded: share the least-used lane rather than drop
    laneEnd[lane] = px;
    placed.push({ ...e, x: px, lane });
  }
  return placed;
}

export const eventText = (e: ChartEvent): string => `${ANNOTATION[e.kind].label}: ${e.label}`;

/** Roving focus for the keyboard path: arrows move between points, Home/End jump, anything else stays. */
export function nextIndex(current: number, key: string, count: number): number {
  if (count <= 0) return -1;
  if (key === "ArrowRight" || key === "ArrowDown") return Math.min(count - 1, current + 1);
  if (key === "ArrowLeft" || key === "ArrowUp") return Math.max(0, current - 1);
  if (key === "Home") return 0;
  if (key === "End") return count - 1;
  return current;
}

/** Bars are cut at zero: a bar's height is value over the axis max, never over (max - min). */
export function barExtent(value: number | null, max: number): number {
  if (value == null || !(max > 0)) return 0;
  return Math.max(0, Math.min(1, value / max));
}

/** One Pareto row. Order, shares and the cumulative share are the server's (rules.kpi); the chart only draws them. */
export interface ParetoItem { key: string; label: string; value: number; cumulative?: number | null; href?: string; note?: string; status?: MetricStatus }
