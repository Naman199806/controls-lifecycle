"use client";
/** A small line of the last periods. Every point is also read out in its label. */
import { definitionOf } from "@/features/metric-source/definitions";
import { formatMetric } from "@/features/metric-source/format";

export function MetricTrend({ kpi, values, unit, label }: { kpi: string; values: (number | null)[]; unit?: string; label?: string }) {
  const pts = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (pts.length < 2) return <div className="h-8 text-xs text-ink-faint">No trend yet</div>;
  const W = 120, H = 32;
  const lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]));
  const x = (i: number) => (i / Math.max(1, values.length - 1)) * W;
  const y = (v: number) => (hi === lo ? H / 2 : H - 2 - ((v - lo) / (hi - lo)) * (H - 4));
  const d = definitionOf(kpi);
  const said = `${label ?? `${d.name} trend`}: ${values.map((v) => formatMetric(v, unit ?? d.unit)).join(", ")}`;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-8 w-[120px] max-w-full" role="img" aria-label={said}>
      <polyline fill="none" stroke="currentColor" strokeWidth={1.5} className="text-accent" points={pts.map(([i, v]) => `${x(i)},${y(v)}`).join(" ")} />
    </svg>
  );
}
