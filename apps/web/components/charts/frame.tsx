"use client";
/** The shell every chart sits in: title, "show as table" (also the screen-reader view), an events toggle,
 *  the loading skeleton and the empty state. Print shows the chart and hides the buttons. */
import { useId, useState, type ReactNode } from "react";
import { cx, Skeleton } from "@/components/ui/primitives";
import { NextStep } from "@/features/empty-states/next-step";
import type { StepKey } from "@/features/empty-states/logic";
import type { TableView } from "./spec";

export interface ChartEmpty { step: StepKey; title: string; why: string; label?: string; href?: string }

export type ChartShape = "line" | "bars" | "pareto" | "stacked" | "strip" | "timeline";
const SHAPE_H: Record<ChartShape, string> = { line: "h-44", bars: "h-40", pareto: "h-40", stacked: "h-28", strip: "h-24", timeline: "h-24" };

/** A placeholder with the chart's footprint, so nothing below it jumps when the data arrives (239). */
export function ChartSkeleton({ shape = "line", label = "Loading chart" }: { shape?: ChartShape; label?: string }) {
  return (
    <div role="status" aria-live="polite" data-chart-skeleton={shape} className={cx("flex w-full items-end gap-1.5", SHAPE_H[shape])}>
      <span className="sr-only">{label}</span>
      {shape === "line" || shape === "timeline"
        ? <Skeleton className="h-full w-full" />
        : Array.from({ length: shape === "strip" ? 24 : 6 }, (_, i) => <Skeleton key={i} className={cx("flex-1", shape === "pareto" ? "h-2" : "")} />)}
    </div>
  );
}

export interface ChartFrameProps {
  title: string;
  /** One line under the title: the unit, the period, the source. */
  caption?: ReactNode;
  shape?: ChartShape;
  loading?: boolean;
  /** Nothing to draw: a NextStep is shown instead of an empty axis. */
  empty?: ChartEmpty | null;
  isEmpty?: boolean;
  table: TableView;
  /** True when markers can be drawn; shows the toggle. */
  hasEvents?: boolean;
  eventsDefault?: boolean;
  /** The page already has a heading for this chart: keep the title for screen readers only. */
  hideTitle?: boolean;
  className?: string;
  children: (o: { showEvents: boolean }) => ReactNode;
  testId?: string;
}

export function ChartFrame({ title, caption, shape = "line", loading, empty, isEmpty, table, hasEvents, eventsDefault = true, hideTitle, className, children, testId }: ChartFrameProps) {
  const [asTable, setAsTable] = useState(false);
  const [showEvents, setShowEvents] = useState(eventsDefault);
  const id = useId();
  const btn = "rounded border border-line-strong px-2 py-0.5 text-xs text-ink-muted hover:bg-surface-sunken aria-pressed:bg-surface-sunken aria-pressed:text-ink min-h-11 md:min-h-0";
  return (
    <figure data-chart={shape} data-testid={testId} className={cx("min-w-0 break-inside-avoid", className)}>
      <figcaption className="mb-1 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span>
          <span className={hideTitle ? "sr-only" : "text-xs font-semibold text-ink"}>{title}</span>
          {caption && !hideTitle && <span className="ml-2 text-xs text-ink-muted">{caption}</span>}
        </span>
        {!loading && !isEmpty && (
          <span className="flex gap-1.5 print:hidden">
            {hasEvents && <button type="button" className={btn} aria-pressed={showEvents} onClick={() => setShowEvents((v) => !v)}>Events</button>}
            <button type="button" className={btn} aria-pressed={asTable} aria-controls={id} onClick={() => setAsTable((v) => !v)}>
              {asTable ? "Show as chart" : "Show as table"}
            </button>
          </span>
        )}
      </figcaption>
      <div id={id}>
        {loading ? <ChartSkeleton shape={shape} />
          : isEmpty ? (empty ? <NextStep step={empty.step} title={empty.title} why={empty.why} label={empty.label} href={empty.href} /> : <p className="py-6 text-xs text-ink-muted">No data yet.</p>)
            : asTable ? <ChartTable title={title} table={table} /> : children({ showEvents })}
      </div>
    </figure>
  );
}

export function ChartTable({ title, table }: { title: string; table: TableView }) {
  return (
    <div className="max-h-72 overflow-auto rounded border border-line">
      <table className="w-full text-left text-xs tabular-nums" data-chart-table="">
        <caption className="sr-only">{title}</caption>
        <thead className="bg-surface-sunken text-ink-muted">
          <tr>{table.columns.map((c) => <th key={c} scope="col" className="px-2 py-1 font-medium">{c}</th>)}</tr>
        </thead>
        <tbody>
          {table.rows.map((r, i) => (
            <tr key={i} className="border-t border-line">
              {r.map((cell, j) => j === 0 ? <th key={j} scope="row" className="px-2 py-1 font-normal text-ink">{cell}</th> : <td key={j} className="px-2 py-1 text-ink">{cell}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The tooltip bubble, placed in percent of the chart box so it follows the SVG when it scales. */
export function Tip({ at, children }: { at: { x: number; y: number; w: number; h: number } | null; children: ReactNode }) {
  if (!at) return null;
  const left = (at.x / at.w) * 100;
  return (
    <div role="tooltip" data-chart-tip="" style={{ left: `${left}%`, top: `${(at.y / at.h) * 100}%` }}
      className={cx("pointer-events-none absolute z-10 max-w-56 -translate-y-full rounded-md border border-line bg-surface px-2 py-1 text-xs text-ink shadow-pop",
        left > 70 ? "-translate-x-full" : left < 30 ? "" : "-translate-x-1/2")}>
      {children}
    </div>
  );
}
