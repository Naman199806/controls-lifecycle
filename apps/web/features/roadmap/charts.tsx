"use client";
/** Two small single-series SVG charts (no chart library): risk points over the plan years and spend per year
 *  against the budget cap. One series each, so no legend; every mark has a hover title and the same numbers are
 *  in the year table next to them. */
import { bars, formatMoney, linePoints, ticks } from "./logic";

const W = 560;
const H = 190;
const PAD = { l: 52, r: 16, t: 12, b: 26 };

function Grid({ max, iw, ih, money }: { max: number; iw: number; ih: number; money?: boolean }) {
  const ts = ticks(max);
  const top = ts[ts.length - 1] || 1;
  return (
    <>
      {ts.map((t) => {
        const y = PAD.t + ih - (t / top) * ih;
        return (
          <g key={t}>
            <line x1={PAD.l} x2={PAD.l + iw} y1={y} y2={y} className="stroke-line" strokeWidth={1} />
            <text x={PAD.l - 6} y={y + 4} textAnchor="end" className="fill-ink-faint text-[11px] tabular-nums">
              {money ? formatMoney(t) : t}
            </text>
          </g>
        );
      })}
    </>
  );
}

/** Risk points now and at the end of each plan year. */
export function RiskChart({ points, title = "Risk points over the plan" }: {
  points: { label: string; risk: number }[]; title?: string;
}) {
  const iw = W - PAD.l - PAD.r - 24;
  const ih = H - PAD.t - PAD.b;
  const top = ticks(Math.max(1, ...points.map((p) => p.risk))).slice(-1)[0] || 1;
  const pts = linePoints(points.map((p) => ({ label: p.label, value: p.risk })), iw, ih)
    .map((p) => ({ ...p, y: ih - (p.value / top) * ih }));
  const path = pts.map((p, i) => `${i ? "L" : "M"}${(PAD.l + 12 + p.x).toFixed(1)},${(PAD.t + p.y).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${title}: ${points.map((p) => `${p.label} ${p.risk}`).join(", ")}`}
      className="h-auto w-full">
      <Grid max={Math.max(1, ...points.map((p) => p.risk))} iw={iw + 24} ih={ih} />
      <path d={path} fill="none" className="stroke-accent" strokeWidth={2.5} strokeLinejoin="round" strokeLinecap="round" />
      {pts.map((p) => (
        <g key={p.label}>
          <text x={PAD.l + 12 + p.x} y={H - 6} textAnchor="middle" className="fill-ink-muted text-[11px]">{p.label}</text>
          <circle cx={PAD.l + 12 + p.x} cy={PAD.t + p.y} r={12} fill="transparent">
            <title>{`${p.label}: ${p.value} risk points`}</title>
          </circle>
          <circle cx={PAD.l + 12 + p.x} cy={PAD.t + p.y} r={4} className="fill-accent stroke-surface" strokeWidth={2}
            pointerEvents="none" />
          <text x={PAD.l + 12 + p.x} y={PAD.t + p.y - 8} textAnchor="middle" className="fill-ink text-[11px] font-medium tabular-nums">
            {p.value}
          </text>
        </g>
      ))}
    </svg>
  );
}

/** Spend per year (high end) as bars, with the year's budget cap as a tick when there is one. */
export function SpendChart({ years, title = "Spend per year (high end) and budget cap" }: {
  years: { year: number; spend: number; budget: number | null; over?: boolean }[]; title?: string;
}) {
  const iw = W - PAD.l - PAD.r;
  const ih = H - PAD.t - PAD.b;
  const max = Math.max(1, ...years.map((y) => Math.max(y.spend, y.budget ?? 0)));
  const top = ticks(max).slice(-1)[0] || 1;
  const bs = bars(years.map((y) => ({ label: String(y.year), value: y.spend })), iw, ih, 0.45)
    .map((b) => ({ ...b, height: (b.value / top) * ih, y: ih - (b.value / top) * ih }));
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img"
      aria-label={`${title}: ${years.map((y) => `${y.year} ${formatMoney(y.spend)}${y.budget != null ? ` of ${formatMoney(y.budget)}` : ""}`).join(", ")}`}
      className="h-auto w-full">
      <Grid max={max} iw={iw} ih={ih} money />
      {bs.map((b, i) => {
        const y = years[i];
        const capY = y.budget != null ? PAD.t + ih - (y.budget / top) * ih : null;
        return (
          <g key={b.label}>
            <rect x={PAD.l + b.x} y={PAD.t + b.y} width={b.width} height={Math.max(b.height, 0)} rx={3}
              className={y.over ? "fill-danger" : "fill-ink-muted"}>
              <title>{`${b.label}: ${formatMoney(y.spend)}${y.budget != null ? ` of a ${formatMoney(y.budget)} cap` : ""}`}</title>
            </rect>
            {capY != null && (
              <line x1={PAD.l + b.x - 6} x2={PAD.l + b.x + b.width + 6} y1={capY} y2={capY} className="stroke-accent-strong"
                strokeWidth={2} strokeDasharray="4 3" pointerEvents="none" />
            )}
            <text x={PAD.l + b.x + b.width / 2} y={H - 6} textAnchor="middle" className="fill-ink-muted text-[11px]">{b.label}</text>
          </g>
        );
      })}
    </svg>
  );
}
