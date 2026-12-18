"use client";
/** A tiny trend with no axes. The last point is dotted, in the warning colour when the KPI got worse over the span
 *  (by its direction). Every value is read out in the label. */
import { definitionOf } from "@/features/metric-source/definitions";
import { formatMetric } from "@/features/metric-source/format";
import { markColor, SERIES_COLORS, TOKEN, toneOfChange } from "@/features/chart-theme";

export function Sparkline({ kpi, values, unit, label, className }: { kpi: string; values: (number | null)[]; unit?: string; label?: string; className?: string }) {
  const pts = values.map((v, i) => [i, v] as const).filter((p): p is readonly [number, number] => p[1] != null);
  if (pts.length < 2) return <div className="h-8 text-xs text-ink-faint">No trend yet</div>;
  const W = 120, H = 32;
  const lo = Math.min(...pts.map((p) => p[1])), hi = Math.max(...pts.map((p) => p[1]));
  const x = (i: number) => (i / Math.max(1, values.length - 1)) * (W - 6) + 3;
  const y = (v: number) => (hi === lo ? H / 2 : H - 3 - ((v - lo) / (hi - lo)) * (H - 6));
  const d = definitionOf(kpi);
  const said = `${label ?? `${d.name} trend`}: ${values.map((v) => formatMetric(v, unit ?? d.unit)).join(", ")}`;
  const [, fv] = pts[0], [li, lv] = pts[pts.length - 1];
  const tone = toneOfChange(kpi, lv - fv);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={className ?? "h-8 w-[120px] max-w-full"} role="img" aria-label={said} data-sparkline="" data-tone={tone}>
      <title>{said}</title>
      <polyline fill="none" stroke={SERIES_COLORS[0]} strokeWidth={1.5} strokeLinejoin="round" strokeLinecap="round" points={pts.map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ")} />
      <circle cx={x(li)} cy={y(lv)} r={2.5} fill={markColor(tone, SERIES_COLORS[0])} stroke={TOKEN.surface.css} strokeWidth={1} />
    </svg>
  );
}

/** Tiny columns from zero (findings per week). Worse-is-more, so the warning colour. Each value is read out. */
export function MiniBars({ values, label }: { values: number[]; label: string }) {
  const max = Math.max(1, ...values);
  return (
    <ol aria-label={label} className="flex h-10 items-end gap-1" data-minibars="">
      {values.map((n, i) => (
        <li key={i} className="w-3 rounded-sm" style={{ height: `${n ? Math.max(15, (100 * n) / max) : 4}%`, background: n ? TOKEN.warn.css : TOKEN.grid.css }}><span className="sr-only">{n}</span></li>
      ))}
    </ol>
  );
}
