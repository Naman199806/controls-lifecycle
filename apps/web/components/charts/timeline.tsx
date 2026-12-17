"use client";
/** Stops (or any spans) along plant time, left to right, one lane per machine. Unplanned spans take the warning
 *  colour; planned ones are neutral. A span with a source is a link. */
import { useState } from "react";
import { markColor, TOKEN } from "@/features/chart-theme";
import { ChartFrame, Tip, type ChartEmpty } from "./frame";
import { linear, timeTicks } from "./scale";
import { toTable } from "./spec";
import { formatMetric } from "@/features/metric-source/format";
import { useActive } from "./use-active";

export interface Span { key: string; lane: string; label: string; start: number; end: number; planned?: boolean; href?: string }

const W = 640, ROW = 20;

export function Timeline({ title, caption, spans, start, end, tz = "UTC", shiftStarts, loading, empty, className, testId }: {
  title: string; caption?: string; spans: Span[]; start: number; end: number; tz?: string; shiftStarts?: string[];
  loading?: boolean; empty?: ChartEmpty; className?: string; testId?: string;
}) {
  const lanes = Array.from(new Set(spans.map((s) => s.lane)));
  const pad = { l: 90, r: 10, t: 6, b: 20 };
  const H = pad.t + pad.b + Math.max(1, lanes.length) * ROW;
  const x = linear({ min: start, max: end > start ? end : start + 1 }, pad.l, W - pad.r);
  const minutes = (s: Span) => Math.round((s.end - s.start) / 60_000);
  const { active, setActive, open, onKeyDown } = useActive(spans.map((s) => s.href));
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const act = active != null ? spans[active] : null;
  const table = toTable([{ key: "m", label: "Minutes", points: spans.map((s) => ({ key: s.key, label: `${s.lane} · ${s.label}`, value: minutes(s) })) }], "min", "Span");
  const ticks = timeTicks(start, end, { tz, shiftStarts });
  return (
    <ChartFrame title={title} caption={caption ?? "plant time"} shape="timeline" loading={loading} empty={empty} isEmpty={spans.length === 0} table={table} className={className} testId={testId}>
      {() => (
        <div className="relative">
          <svg viewBox={`0 0 ${W} ${H}`} role="group" tabIndex={0} onKeyDown={onKeyDown} onBlur={() => setActive(null)} onMouseLeave={() => setActive(null)}
            aria-label={`${title}. Use the arrow keys to move between spans.`} className="h-auto w-full rounded outline-offset-2 focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent">
            {ticks.map((t) => (
              <g key={t.t}>
                <line x1={x(t.t)} x2={x(t.t)} y1={pad.t} y2={H - pad.b} stroke={TOKEN.grid.css} />
                <text x={x(t.t)} y={H - 6} textAnchor="middle" className="fill-ink-muted text-[10px]">{t.label}</text>
              </g>
            ))}
            {lanes.map((l, i) => <text key={l} x={pad.l - 6} y={pad.t + i * ROW + 13} textAnchor="end" className="fill-ink-muted text-[10px]">{l.length > 14 ? `${l.slice(0, 13)}…` : l}</text>)}
            {spans.map((s, i) => {
              const lane = lanes.indexOf(s.lane);
              const x0 = Math.max(pad.l, x(s.start)), x1 = Math.min(W - pad.r, x(s.end));
              if (x1 < pad.l || x0 > W - pad.r) return null;
              return (
                <rect key={s.key} data-span={s.key} data-planned={s.planned ? "1" : "0"} x={x0} y={pad.t + lane * ROW + 3} width={Math.max(2, x1 - x0)} height={ROW - 6} rx={2}
                  fill={s.planned ? TOKEN.faint.css : markColor("warn", TOKEN.info.css)} className={s.href ? "cursor-pointer" : ""}
                  stroke={active === i ? TOKEN.ink.css : "none"} strokeWidth={1.5}
                  onMouseEnter={() => { setActive(i); setPos({ x: (x0 + x1) / 2, y: pad.t + lane * ROW }); }} onClick={() => open(i)} />
              );
            })}
          </svg>
          <Tip at={act && pos ? { ...pos, w: W, h: H } : null}>{act && <>{act.lane}: {act.label} · {formatMetric(minutes(act), "min")}{act.planned ? " · planned" : ""}</>}</Tip>
        </div>
      )}
    </ChartFrame>
  );
}
