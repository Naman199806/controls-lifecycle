"use client";
/** Small hand-drawn SVG charts (no chart library). Every value is also written as text. */
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio, ratioText } from "@/features/metric-source/format";
import type { Bar, TrendPoint } from "./types";

const W = 320;
const H = 150;

export function Bars({ title, data }: { title: string; data: Bar[] }) {
  const top = Math.max(0, ...data.map((d) => d.value));
  const step = W / Math.max(data.length, 1);
  return (
    <figure className="min-w-0 break-inside-avoid">
      <figcaption className="text-xs font-semibold text-ink">{title}</figcaption>
      {top === 0 ? <p className="py-6 text-xs text-ink-muted">no data yet</p> : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}: ${data.map((d) => `${d.label} ${d.value}`).join(", ")}`} className="h-auto w-full">
          {data.map((d, i) => {
            const h = (d.value / top) * (H - 40);
            const x = step * i + step / 2;
            return (
              <g key={d.label}>
                <rect x={x - Math.min(step * 0.3, 18)} y={H - 20 - h} width={Math.min(step * 0.6, 36)} height={h} className="fill-info" />
                <text x={x} y={H - 24 - h} textAnchor="middle" className="fill-ink text-xs tabular-nums">{d.value}</text>
                <text x={x} y={H - 6} textAnchor="middle" className="fill-ink-muted text-[10px]">{d.label}</text>
              </g>
            );
          })}
        </svg>
      )}
    </figure>
  );
}

export function Trend({ title, data }: { title: string; data: TrendPoint[] }) {
  const last = [...data].reverse().find((p) => p.lines != null);
  const step = (W - 30) / Math.max(data.length, 1);
  const x = (i: number) => 30 + step * i + step / 2;
  const y = (v: number) => H - 20 - Math.min(v, 1) * (H - 40);
  const path = (key: "lines" | "plant") => data.reduce((d, p, i) => {
    const v = p[key];
    if (v == null) return d;
    return `${d}${i > 0 && data[i - 1][key] != null ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)} `;
  }, "");
  const empty = data.every((p) => p.lines == null && p.plant == null);
  return (
    <figure className="min-w-0 break-inside-avoid">
      <figcaption className="text-xs font-semibold text-ink">{title} <span className="font-normal text-ink-muted">(their lines solid, plant dashed)</span></figcaption>
      {last && <p className="text-xs text-ink-muted">{last.label}: their lines <MetricValue kpi="oee" value={fromRatio(last.lines)} period={last.label} /> · plant <MetricValue kpi="oee" value={fromRatio(last.plant)} period={last.label} /></p>}
      {empty ? <p className="py-6 text-xs text-ink-muted">no data yet</p> : (
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title} className="h-auto w-full">
          {[0, 0.5, 1].map((g) => (
            <g key={g}>
              <line x1={30} x2={W} y1={y(g)} y2={y(g)} className="stroke-line" />
              <text x={24} y={y(g) + 3} textAnchor="end" className="fill-ink-faint text-[10px]">{ratioText(g)}</text>
            </g>
          ))}
          <path d={path("plant")} fill="none" className="stroke-ink-faint" strokeWidth={2} strokeDasharray="4 3" />
          <path d={path("lines")} fill="none" className="stroke-info" strokeWidth={2} />
          {data.map((p, i) => (
            <g key={p.label}>
              {p.lines != null && <circle cx={x(i)} cy={y(p.lines)} r={2.5} className="fill-info"><title>{`${p.label}: their lines ${ratioText(p.lines)}`}</title></circle>}
              {(data.length <= 6 || i % 2 === 0) && <text x={x(i)} y={H - 6} textAnchor="middle" className="fill-ink-muted text-[10px]">{p.label}</text>}
            </g>
          ))}
        </svg>
      )}
    </figure>
  );
}
