"use client";
/** A trend over time. Time runs left to right in plant time, the goal is a dashed line, worse-than-goal points
 *  take the warning colour (by the KPI's direction), no second axis, series are labelled at their line end. */
import { markColor, SERIES_COLORS, SERIES_DASH, TOKEN, toneAgainst, ANNOTATION } from "@/features/chart-theme";
import { MAX_SERIES } from "@/features/chart-theme";
import { formatMetric } from "@/features/metric-source/format";
import { ChartFrame, Tip, type ChartEmpty } from "./frame";
import { linear, thinLabels, timeTicks, valueDomain, niceTicks } from "./scale";
import { eventText, placeEvents, pointText, toTable, type ChartEvent, type ChartMeta, type ChartSeries } from "./spec";
import { useActive } from "./use-active";

const W = 640, H = 190;

export interface LineTrendProps extends ChartMeta {
  title: string;
  caption?: string;
  series: ChartSeries[];
  /** Time zone of the plant: ticks and day edges follow it, never the browser's. */
  tz?: string;
  shiftStarts?: string[];
  events?: ChartEvent[];
  loading?: boolean;
  empty?: ChartEmpty;
  hideTitle?: boolean;
  className?: string;
  testId?: string;
}

export function LineTrend({ title, caption, series, unit, kpi, goal, goalLabel = "Goal", tz = "UTC", shiftStarts, events = [], loading, empty, hideTitle, className, testId }: LineTrendProps) {
  const shown = series.slice(0, MAX_SERIES);
  const main = shown.find((s) => !s.reference) ?? shown[0];
  const timed = shown.every((s) => s.points.every((p) => p.t != null)) && shown.some((s) => s.points.length > 0);
  const isEmpty = !shown.some((s) => s.points.some((p) => p.value != null));
  const labelRoom = shown.length > 1 ? 74 : 12;
  const pad = { l: 44, r: Math.max(labelRoom, goal != null ? 58 : 0), t: 22, b: 24 };
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const all = shown.flatMap((s) => s.points.map((p) => p.value));
  const dom = valueDomain(all, { kind: "line", include: [goal], cap: unit === "%" ? 100 : undefined });
  const y = linear(dom, pad.t + ih, pad.t);
  const ts = shown.flatMap((s) => s.points.map((p) => p.t ?? 0));
  const t0 = timed ? Math.min(...ts) : 0, t1 = timed ? Math.max(...ts) : 0;
  const n = Math.max(0, ...shown.map((s) => s.points.length));
  const x = timed ? linear({ min: t0, max: t1 === t0 ? t0 + 1 : t1 }, pad.l, pad.l + iw) : (i: number) => pad.l + (n > 1 ? (i / (n - 1)) * iw : iw / 2);
  const px = (s: ChartSeries, i: number) => (timed ? x(s.points[i].t as number) : x(i));
  const hrefs = main?.points.map((p) => p.href) ?? [];
  const { active, setActive, open, go, onKeyDown } = useActive(hrefs);
  const ticks = timed ? timeTicks(t0, t1, { tz, shiftStarts }) : [];
  const keep = thinLabels(main?.points.length ?? 0, 8);
  const placed = timed ? placeEvents(events, (t) => x(t), W - pad.r, 14, 2).filter((e) => e.x >= pad.l) : [];
  const activePoint = active != null && main ? main.points[active] : null;
  const table = toTable(shown, unit);
  const path = (s: ChartSeries) => s.points.reduce((d, p, i) => (p.value == null ? d : `${d}${i > 0 && s.points[i - 1].value != null ? "L" : "M"}${px(s, i).toFixed(1)},${y(p.value).toFixed(1)} `), "");

  return (
    <ChartFrame title={title} caption={caption ?? unitCaption(unit)} shape="line" loading={loading} empty={empty} isEmpty={isEmpty} table={table} hideTitle={hideTitle}
      hasEvents={timed && events.length > 0} className={className} testId={testId}>
      {({ showEvents }) => (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} role="img" tabIndex={0} onKeyDown={onKeyDown} onBlur={() => setActive(null)} onMouseLeave={() => setActive(null)}
            aria-label={`${title}. Use the arrow keys to move between points${hrefs.some(Boolean) ? ", Enter to open the source" : ""}.`}
            className="h-auto w-full rounded outline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
            {niceTicks(dom.min, dom.max).filter((v) => v <= dom.max).map((v) => (
              <g key={v}>
                <line x1={pad.l} x2={pad.l + iw} y1={y(v)} y2={y(v)} stroke={TOKEN.grid.css} strokeWidth={1} />
                <text x={pad.l - 6} y={y(v) + 4} textAnchor="end" className="fill-ink-faint text-xs tabular-nums">{formatMetric(v, unit).replace(/\.0(?=%|\s|$)/, "")}</text>
              </g>
            ))}
            {timed ? ticks.map((tk) => (
              <text key={tk.t} x={x(tk.t)} y={H - 6} textAnchor="middle" className={tk.major ? "fill-ink text-xs" : "fill-ink-muted text-xs"}>{tk.label}</text>
            )) : main?.points.map((p, i) => keep[i] && <text key={p.key} x={px(main, i)} y={H - 6} textAnchor="middle" className="fill-ink-muted text-xs">{p.label}</text>)}
            {goal != null && (
              <g>
                <line x1={pad.l} x2={pad.l + iw} y1={y(goal)} y2={y(goal)} stroke={TOKEN.ink.css} strokeWidth={1.25} strokeDasharray="5 4" data-goal="" />
                <text x={pad.l + iw + 4} y={y(goal) + 4} className="fill-ink text-xs">{goalLabel} {formatMetric(goal, unit)}</text>
              </g>
            )}
            {showEvents && placed.map((e) => (
              <g key={e.key} data-event={e.kind}>
                <line x1={e.x} x2={e.x} y1={6 + e.lane * 12} y2={pad.t + ih} stroke={TOKEN.faint.css} strokeWidth={1} strokeDasharray="1 3" />
                <g transform={`translate(${e.x},${6 + e.lane * 12})`} className={e.href ? "cursor-pointer" : ""} onClick={() => go(e.href)}>
                  <circle r={6} fill={TOKEN.surface.css} stroke={TOKEN.slate.css} strokeWidth={1.25}><title>{eventText(e)}</title></circle>
                  <text y={3} textAnchor="middle" className="fill-ink text-[8px] font-semibold" pointerEvents="none">{ANNOTATION[e.kind].glyph}</text>
                </g>
              </g>
            ))}
            {shown.map((s, si) => {
              const color = s.reference ? TOKEN.faint.css : SERIES_COLORS[si % SERIES_COLORS.length];
              const last = [...s.points].reverse().find((p) => p.value != null);
              return (
                <g key={s.key} data-series={s.key}>
                  <path d={path(s)} fill="none" stroke={color} strokeWidth={s.reference ? 1.75 : 2.25} strokeDasharray={s.reference ? "4 3" : SERIES_DASH[si % SERIES_DASH.length]} strokeLinejoin="round" strokeLinecap="round" />
                  {s === main && s.points.map((p, i) => p.value != null && (
                    <circle key={p.key} cx={px(s, i)} cy={y(p.value)} r={active === i ? 5.5 : 3.5} pointerEvents="none"
                      fill={markColor(toneAgainst(kpi, p.value, goal), color)} stroke={TOKEN.surface.css} strokeWidth={1.5} data-tone={toneAgainst(kpi, p.value, goal)} />
                  ))}
                  {shown.length > 1 && last && (
                    <text x={px(s, s.points.indexOf(last)) + 6} y={y(last.value as number) + 4} className="fill-ink text-xs">{s.label.length > 12 ? `${s.label.slice(0, 11)}…` : s.label}</text>
                  )}
                </g>
              );
            })}
            {main?.points.map((p, i) => p.value != null && (
              <circle key={p.key} cx={px(main, i)} cy={y(p.value)} r={12} fill="transparent" className={p.href ? "cursor-pointer" : ""}
                onMouseEnter={() => setActive(i)} onClick={() => open(i)} />
            ))}
          </svg>
          <Tip at={activePoint && main && activePoint.value != null && active != null ? { x: px(main, active), y: y(activePoint.value), w: W, h: H } : null}>
            {activePoint && <TipBody main={main} i={active as number} shown={shown} unit={unit} />}
          </Tip>
          <span className="sr-only" aria-live="polite">{activePoint ? pointText(activePoint, unit) : ""}</span>
        </div>
      )}
    </ChartFrame>
  );

}

function TipBody({ main, i, shown, unit }: { main: ChartSeries; i: number; shown: ChartSeries[]; unit: string }) {
  const p = main.points[i];
  return (
    <>
      <div className="font-medium">{pointText(p, unit)}</div>
      {shown.filter((s) => s !== main).map((s) => {
        const q = s.points.find((o) => o.key === p.key);
        return q ? <div key={s.key} className="text-ink-muted">{s.label}: {formatMetric(q.value, unit)}</div> : null;
      })}
      {p.href && <div className="text-ink-muted">Click to open</div>}
    </>
  );
}

export const unitCaption = (unit: string): string => (unit === "%" ? "percent" : unit === "min" || unit === "minutes" ? "minutes" : unit);
