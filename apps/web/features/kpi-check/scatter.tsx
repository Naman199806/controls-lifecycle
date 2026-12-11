"use client";
/** Plant (x) vs Racklore (y) for one KPI: the diagonal is perfect agreement, the shaded band is ±2 points.
 *  Shifts outside the band are drawn as red diamonds (shape and colour, never colour alone); every point has a
 *  hover title, and the same numbers are in the table below. Clicking a point opens that shift. */
import { KPI_LABEL, pct, points, scatter } from "./logic";
import type { KpiCheckShift, KpiName } from "./types";

const S = 360;
const PAD = { l: 48, r: 12, t: 12, b: 40 };

export function KpiScatter({ shifts, kpi, tolerance, onPick }: {
  shifts: KpiCheckShift[]; kpi: KpiName; tolerance: number; onPick?: (key: string) => void;
}) {
  const g = scatter(shifts, kpi);
  const iw = S - PAD.l - PAD.r;
  const ih = S - PAD.t - PAD.b;
  const sx = (v: number) => PAD.l + ((v - g.lo) / (g.hi - g.lo)) * iw;
  const sy = (v: number) => PAD.t + ih - ((v - g.lo) / (g.hi - g.lo)) * ih;
  const t = tolerance / 100;
  const band = [
    [g.lo, g.lo + t], [g.hi, g.hi + t], [g.hi, g.hi - t], [g.lo, g.lo - t],
  ].map(([x, y]) => `${sx(x).toFixed(1)},${sy(y).toFixed(1)}`).join(" ");
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => g.lo + f * (g.hi - g.lo));
  const misses = g.points.filter((p) => p.miss).length;
  const label = `${KPI_LABEL[kpi]}: plant's value against Racklore's for ${g.points.length} shifts; ${misses} outside ±${tolerance} points`;
  return (
    <figure className="w-full">
      <svg viewBox={`0 0 ${S} ${S}`} role="img" aria-label={label} className="mx-auto h-auto w-full max-w-[420px]">
        <defs>
          <clipPath id="kpi-plot"><rect x={PAD.l} y={PAD.t} width={iw} height={ih} /></clipPath>
        </defs>
        {ticks.map((v) => (
          <g key={v}>
            <line x1={PAD.l} x2={S - PAD.r} y1={sy(v)} y2={sy(v)} className="stroke-line" strokeWidth={1} />
            <line y1={PAD.t} y2={S - PAD.b} x1={sx(v)} x2={sx(v)} className="stroke-line" strokeWidth={1} />
            <text x={PAD.l - 6} y={sy(v) + 4} textAnchor="end" className="fill-ink-faint text-[11px] tabular-nums">{pct(v, 0)}</text>
            <text x={sx(v)} y={S - PAD.b + 16} textAnchor="middle" className="fill-ink-faint text-[11px] tabular-nums">{pct(v, 0)}</text>
          </g>
        ))}
        <g clipPath="url(#kpi-plot)">
          <polygon points={band} className="fill-success-soft" />
          <line x1={sx(g.lo)} y1={sy(g.lo)} x2={sx(g.hi)} y2={sy(g.hi)} className="stroke-success" strokeWidth={1.5} strokeDasharray="4 3" />
        </g>
        <text x={PAD.l + iw / 2} y={S - 6} textAnchor="middle" className="fill-ink-muted text-[12px]">Plant&apos;s own {KPI_LABEL[kpi]}</text>
        <text x={14} y={PAD.t + ih / 2} textAnchor="middle" transform={`rotate(-90 14 ${PAD.t + ih / 2})`} className="fill-ink-muted text-[12px]">Racklore&apos;s {KPI_LABEL[kpi]}</text>
        {g.points.map((p) => {
          const cx = sx(p.x);
          const cy = sy(p.y);
          const title = `${p.label}: plant ${pct(p.plant)}, Racklore ${pct(p.racklore)} (${points((p.racklore - p.plant) * 100)})${p.warned ? " · coverage warning" : ""}`;
          return (
            <g key={p.key} onClick={onPick ? () => onPick(p.key) : undefined} className={onPick ? "cursor-pointer" : undefined}>
              <circle cx={cx} cy={cy} r={9} fill="transparent"><title>{title}</title></circle>
              {p.miss
                ? <path d={`M${cx},${cy - 5.5} L${cx + 5.5},${cy} L${cx},${cy + 5.5} L${cx - 5.5},${cy} Z`} className="fill-danger stroke-surface" strokeWidth={1} pointerEvents="none" data-miss />
                : <circle cx={cx} cy={cy} r={3.5} className="fill-info stroke-surface" strokeWidth={1} pointerEvents="none" />}
            </g>
          );
        })}
      </svg>
      <figcaption className="mt-2 flex flex-wrap justify-center gap-x-4 gap-y-1 text-xs text-ink-muted">
        <span className="inline-flex items-center gap-1.5"><span aria-hidden className="size-2.5 rounded-full bg-info" /> within ±{tolerance} points</span>
        <span className="inline-flex items-center gap-1.5"><span aria-hidden className="size-2.5 rotate-45 bg-danger" /> outside ±{tolerance} points ({misses})</span>
        <span className="inline-flex items-center gap-1.5"><span aria-hidden className="h-2.5 w-4 bg-success-soft" /> ±{tolerance} point band</span>
        {g.skipped > 0 && <span>{g.skipped} shift{g.skipped === 1 ? "" : "s"} without a plant value not drawn</span>}
      </figcaption>
    </figure>
  );
}
