"use client";
/** Two small single-series SVG charts (no chart library): OEE per day and the loss Pareto.
 *  One series each, so no legend; every mark has a hover title and the same numbers are in the tables. */
import Link from "next/link";
import { minutesText, ratioText } from "@/features/metric-source/format";
import { dayLabel, paretoBars, trendPoints } from "./logic";
import type { KpiLoss, KpiOee } from "./types";

const W = 640;
const H = 180;
const PAD = { l: 40, r: 28, t: 10, b: 24 };

export function OeeTrendChart({ days }: { days: KpiOee[] }) {
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  const pts = trendPoints(days, iw, ih);
  const path = pts.reduce((d, p, i) => {
    if (p.y === null) return d;
    const prev = pts[i - 1];
    return `${d}${!prev || prev.y === null ? "M" : "L"}${(PAD.l + p.x).toFixed(1)},${(PAD.t + p.y).toFixed(1)} `;
  }, "");
  const grid = [0, 0.25, 0.5, 0.75, 1];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="OEE per day" className="h-auto w-full">
      {grid.map((g) => {
        const y = PAD.t + ih - g * ih;
        return (
          <g key={g}>
            <line x1={PAD.l} x2={W - PAD.r} y1={y} y2={y} className="stroke-line" strokeWidth={1} />
            <text x={PAD.l - 6} y={y + 4} textAnchor="end" className="fill-ink-faint text-xs tabular-nums">{ratioText(g)}</text>
          </g>
        );
      })}
      <path d={path} fill="none" className="stroke-info" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      {pts.map((p) => (
        <g key={p.day.key}>
          <text x={PAD.l + p.x} y={H - 6} textAnchor="middle" className="fill-ink-muted text-xs">{dayLabel(p.day.key)}</text>
          {p.y !== null && (
            <g>
              <circle cx={PAD.l + p.x} cy={PAD.t + p.y} r={12} fill="transparent">
                <title>{`${dayLabel(p.day.key)}: OEE ${ratioText(p.day.oee)} (A ${ratioText(p.day.availability)} · P ${ratioText(p.day.performance)} · Q ${ratioText(p.day.quality)})`}</title>
              </circle>
              <circle cx={PAD.l + p.x} cy={PAD.t + p.y} r={4} className="fill-info stroke-surface" strokeWidth={2} pointerEvents="none" />
            </g>
          )}
        </g>
      ))}
    </svg>
  );
}

/** Horizontal bars, biggest loss first, with minutes and cumulative share as text. */
export function ParetoChart({ losses, linkMachines = false }: { losses: KpiLoss[]; linkMachines?: boolean }) {
  const bars = paretoBars(losses);
  return (
    <ol className="space-y-2.5">
      {bars.map(({ loss, width, cumulative }) => {
        const label = linkMachines && loss.machine_href
          ? <Link href={loss.machine_href} className="text-ink hover:underline">{loss.machine_name ?? loss.label}</Link>
          : <span className="text-ink">{linkMachines ? loss.machine_name ?? loss.label : loss.label}</span>;
        return (
          <li key={loss.key} title={`${loss.label}: ${minutesText(loss.minutes)} in ${loss.events} stop${loss.events === 1 ? "" : "s"}, ${ratioText(loss.share)} of unplanned downtime (cumulative ${ratioText(cumulative)})`}>
            <div className="flex items-baseline justify-between gap-3 text-sm">
              <span className="min-w-0 truncate">{label}</span>
              <span className="shrink-0 text-xs text-ink-muted tabular-nums">
                {minutesText(loss.minutes)} · {loss.events} stop{loss.events === 1 ? "" : "s"} · {ratioText(cumulative)} cum.
              </span>
            </div>
            <div className="mt-1 h-2 rounded-full bg-surface-sunken">
              <div className="h-2 rounded-full bg-info" style={{ width: `${Math.max(width * 100, 1.5)}%` }} />
            </div>
          </li>
        );
      })}
    </ol>
  );
}
