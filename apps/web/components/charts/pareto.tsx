"use client";
/** Biggest loss first, bars from zero, the cumulative share as text. Order and shares are the server's. Each row is
 *  a real link when it has a source, so the keyboard and screen reader get it for free. */
import Link from "next/link";
import { SERIES_COLORS, TOKEN } from "@/features/chart-theme";
import { formatMetric, ratioText } from "@/features/metric-source/format";
import { statusLabel, statusOf } from "@/features/metric-source/reading";
import { ChartFrame, type ChartEmpty } from "./frame";
import { barExtent, type ParetoItem } from "./spec";
import { unitCaption } from "./line-trend";

export interface ParetoProps {
  title: string;
  caption?: string;
  items: ParetoItem[];
  unit?: string;
  loading?: boolean;
  empty?: ChartEmpty;
  hideTitle?: boolean;
  className?: string;
  testId?: string;
}

export function Pareto({ title, caption, items, unit = "min", loading, empty, hideTitle, className, testId }: ParetoProps) {
  const max = items.reduce((m, i) => Math.max(m, i.value), 0);
  const cum = (i: ParetoItem) => (i.cumulative == null ? null : ratioText(i.cumulative));
  const table = {
    columns: ["Item", unitCaption(unit), "Cumulative"],
    rows: items.map((i) => [i.label, formatMetric(i.value, unit), cum(i) ?? "—"]),
  };
  return (
    <ChartFrame title={title} caption={caption ?? unitCaption(unit)} shape="pareto" loading={loading} empty={empty} isEmpty={items.length === 0} table={table} hideTitle={hideTitle} className={className} testId={testId}>
      {() => (
        <ol className="space-y-2.5" aria-label={title}>
          {items.map((i) => {
            const text = `${i.label}: ${formatMetric(i.value, unit)}${i.note ? ` · ${i.note}` : ""}${cum(i) ? ` · ${cum(i)} cumulative` : ""}${statusOf(i.value, i.status) === "live" ? "" : ` · ${statusLabel(statusOf(i.value, i.status))}`}`;
            return (
              <li key={i.key} data-pareto={i.key} title={text}>
                <div className="flex items-baseline justify-between gap-3 text-sm">
                  <span className="min-w-0 truncate">{i.href ? <Link href={i.href} className="text-ink hover:underline">{i.label}</Link> : <span className="text-ink">{i.label}</span>}</span>
                  <span className="shrink-0 text-xs text-ink-muted tabular-nums">{formatMetric(i.value, unit)}{i.note ? ` · ${i.note}` : ""}{cum(i) ? ` · ${cum(i)} cum.` : ""}</span>
                </div>
                <div className="mt-1 h-2 rounded-full" style={{ background: "var(--color-surface-sunken)" }} aria-hidden>
                  <div className="h-2 rounded-full" data-bar-extent={barExtent(i.value, max).toFixed(3)}
                    style={{ width: `${Math.max(barExtent(i.value, max) * 100, i.value > 0 ? 1.5 : 0)}%`, background: SERIES_COLORS[0], outline: `0 solid ${TOKEN.surface.css}` }} />
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </ChartFrame>
  );
}

/** A zero-based horizontal track for rows that carry their own text (weekly review, changeovers). */
export function HBar({ value, max, color = SERIES_COLORS[0], height = "h-2" }: { value: number; max: number; color?: string; height?: string }) {
  const f = barExtent(value, max);
  return (
    <span className={`block ${height} rounded-full`} style={{ background: "var(--color-surface-sunken)" }} aria-hidden data-hbar={f.toFixed(3)}>
      <span className={`block ${height} rounded-full`} style={{ width: `${Math.max(f * 100, value > 0 ? 1.5 : 0)}%`, background: color }} />
    </span>
  );
}
