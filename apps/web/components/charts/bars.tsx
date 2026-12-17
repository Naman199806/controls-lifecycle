"use client";
/** Vertical bars. They start at zero, the goal is a dashed line, bars worse than the goal take the warning colour. */
import { markColor, SERIES_COLORS, TOKEN, toneAgainst } from "@/features/chart-theme";
import { formatMetric } from "@/features/metric-source/format";
import { ChartFrame, Tip, type ChartEmpty } from "./frame";
import { linear, niceTicks, thinLabels, valueDomain } from "./scale";
import { barExtent, pointText, toTable, type ChartMeta, type ChartPoint } from "./spec";
import { unitCaption } from "./line-trend";
import { useActive } from "./use-active";

const W = 360, H = 170;

export interface BarsProps extends ChartMeta {
  title: string;
  caption?: string;
  points: ChartPoint[];
  loading?: boolean;
  empty?: ChartEmpty;
  hideTitle?: boolean;
  className?: string;
  testId?: string;
}

export function Bars({ title, caption, points, unit, kpi, goal, goalLabel = "Goal", loading, empty, hideTitle, className, testId }: BarsProps) {
  const pad = { l: 40, r: goal != null ? 52 : 8, t: 16, b: 24 };
  const iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
  const dom = valueDomain(points.map((p) => p.value), { kind: "bars", include: [goal, ...points.map((p) => p.goal)], cap: unit === "%" ? 100 : undefined });
  const y = linear(dom, pad.t + ih, pad.t);
  const step = iw / Math.max(points.length, 1);
  const bw = Math.min(step * 0.62, 40);
  const hrefs = points.map((p) => p.href);
  const { active, setActive, open, onKeyDown } = useActive(hrefs);
  const keep = thinLabels(points.length, 8);
  const cx = (i: number) => pad.l + step * i + step / 2;
  const isEmpty = !points.some((p) => p.value != null && p.value > 0) && !points.some((p) => p.value != null);
  const act = active != null ? points[active] : null;
  return (
    <ChartFrame title={title} caption={caption ?? unitCaption(unit)} shape="bars" loading={loading} empty={empty} isEmpty={isEmpty} table={toTable([{ key: "v", label: unitCaption(unit), points }], unit, "Item")} hideTitle={hideTitle} className={className} testId={testId}>
      {() => (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} role="group" tabIndex={0} onKeyDown={onKeyDown} onBlur={() => setActive(null)} onMouseLeave={() => setActive(null)}
            aria-label={`${title}. Use the arrow keys to move between bars${hrefs.some(Boolean) ? ", Enter to open the source" : ""}.`}
            className="h-auto w-full rounded outline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
            {niceTicks(0, dom.max, 3).filter((v) => v <= dom.max).map((v) => (
              <g key={v}>
                <line x1={pad.l} x2={pad.l + iw} y1={y(v)} y2={y(v)} stroke={v === 0 ? TOKEN.slate.css : TOKEN.grid.css} strokeWidth={1} />
                <text x={pad.l - 6} y={y(v) + 4} textAnchor="end" className="fill-ink-faint text-[10px] tabular-nums">{formatMetric(v, unit)}</text>
              </g>
            ))}
            {points.map((p, i) => {
              const tone = p.worse ? "warn" : toneAgainst(kpi, p.value, p.goal ?? goal);
              const h = barExtent(p.value, dom.max) * ih;
              return (
                <g key={p.key} data-bar={p.key} data-tone={tone}>
                  <rect x={cx(i) - bw / 2} y={pad.t + ih - h} width={bw} height={h} rx={2} fill={markColor(tone, SERIES_COLORS[0])} opacity={active == null || active === i ? 1 : 0.55} />
                  {p.value != null && <text x={cx(i)} y={pad.t + ih - h - 4} textAnchor="middle" className="fill-ink text-[10px] tabular-nums" pointerEvents="none">{formatMetric(p.value, unit)}</text>}
                  {keep[i] && <text x={cx(i)} y={H - 6} textAnchor="middle" className="fill-ink-muted text-[10px]">{p.label}</text>}
                  <rect x={cx(i) - step / 2} y={pad.t} width={step} height={ih + 4} fill="transparent" className={p.href ? "cursor-pointer" : ""} onMouseEnter={() => setActive(i)} onClick={() => open(i)} />
                </g>
              );
            })}
            {points.map((p, i) => p.goal != null && goal == null && (
              <line key={`cap-${p.key}`} x1={cx(i) - bw / 2 - 5} x2={cx(i) + bw / 2 + 5} y1={y(p.goal)} y2={y(p.goal)} stroke={TOKEN.ink.css} strokeWidth={1.75} strokeDasharray="4 3" data-goal="" pointerEvents="none" />
            ))}
            {goal != null && (
              <g>
                <line x1={pad.l} x2={pad.l + iw} y1={y(goal)} y2={y(goal)} stroke={TOKEN.ink.css} strokeWidth={1.25} strokeDasharray="5 4" data-goal="" />
                <text x={pad.l + iw + 4} y={y(goal) + 4} className="fill-ink text-[10px]">{goalLabel} {formatMetric(goal, unit)}</text>
              </g>
            )}
          </svg>
          <Tip at={act && act.value != null && active != null ? { x: cx(active), y: y(act.value), w: W, h: H } : null}>
            {act && <><div className="font-medium">{pointText(act, unit)}</div>{act.href && <div className="text-ink-muted">Click to open</div>}</>}
          </Tip>
          <span className="sr-only" aria-live="polite">{act ? pointText(act, unit) : ""}</span>
        </div>
      )}
    </ChartFrame>
  );
}
