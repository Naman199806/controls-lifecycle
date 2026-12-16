"use client";
/** One KPI as a card: value, goal (225), 4-week trend, change against the last period (good or bad by the KPI's
 *  direction) and data status. Sizes: S (value, goal, status), M (adds the trend), L (larger value). */
import type { ReactNode } from "react";
import { Badge, cx } from "@/components/ui/primitives";
import { definitionOf } from "@/features/metric-source/definitions";
import { changeOf, goalLine, statusLabel, statusOf, type Change } from "@/features/metric-source/reading";
import { useMetricContext } from "@/features/metric-source/use-metric-context";
import { MetricTrend } from "./metric-trend";
import { MetricValue, type MetricValueProps } from "./metric-value";

const SIZE = {
  S: { box: "p-3", value: "text-xl" },
  M: { box: "px-4 py-3", value: "text-2xl" },
  L: { box: "px-5 py-4", value: "text-3xl" },
} as const;
const TONE = { success: "text-success", danger: "text-danger", neutral: "text-ink-muted" } as const;
const BADGE = { live: "success", partial: "accent", no_data: "neutral" } as const;

export interface MetricCardProps extends Omit<MetricValueProps, "className" | "signed"> {
  size?: keyof typeof SIZE;
  label?: ReactNode;
  goal?: number | null;
  /** The last four weeks, oldest first. */
  trend?: (number | null)[];
  previous?: number | null;
  /** A change the rules already worded, used instead of value minus previous. */
  change?: Change | null;
  /** Read the goal and trend of the owner from 225 and 224. */
  context?: boolean;
  tone?: "danger" | "accent";
  children?: ReactNode;
  testId?: string;
}

export function MetricCard({ size = "M", label, goal, trend, previous, change, context = false, tone, children, testId, ...value }: MetricCardProps) {
  const ctx = useMetricContext(value.kpi, value.owner?.id, context);
  const d = definitionOf(value.kpi);
  const unit = value.unit ?? d.unit;
  const state = statusOf(value.value, value.status);
  const moved = change ?? changeOf(value.kpi, value.value, previous);
  const target = goal === undefined ? (context ? ctx.goal : undefined) : goal;
  const points = trend ?? (context ? ctx.trend : undefined);
  return (
    <div data-testid={testId} data-metric-card={value.kpi} data-size={size}
      className={cx("flex min-w-0 flex-col gap-1 rounded-lg border border-line bg-surface shadow-card", SIZE[size].box)}>
      <div className="text-xs font-medium text-ink-muted">{label ?? d.name}</div>
      <MetricValue {...value} className={cx("font-semibold tabular-nums", SIZE[size].value, tone === "danger" ? "text-danger" : tone === "accent" ? "text-accent-strong" : "text-ink")} />
      {target !== undefined && <div className="text-xs text-ink-muted">{goalLine(value.kpi, target, unit)}</div>}
      {moved && <div className={cx("text-xs tabular-nums", TONE[moved.tone])}>{moved.text}</div>}
      {size !== "S" && points && points.length > 0 && <MetricTrend kpi={value.kpi} values={points} unit={unit} />}
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={BADGE[state]}>{statusLabel(state, value.coverage)}</Badge>
        {state !== "live" && value.hint && <span className="text-xs text-ink-faint">{value.hint}</span>}
      </div>
      {children && <div className="text-xs text-ink-muted">{children}</div>}
    </div>
  );
}
