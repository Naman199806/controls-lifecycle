"use client";
/** One KPI number, written the same way on every page. The tooltip gives formula, source, period and data status.
 *  `value` is in the unit of the KPI's definition (percent 0..100: use `fromRatio` for rules.kpi ratios). */
import { definitionOf } from "@/features/metric-source/definitions";
import { formatMetric, signedMetric } from "@/features/metric-source/format";
import { statusOf, tooltipText, type MetricOwner, type MetricStatus } from "@/features/metric-source/reading";

export interface MetricValueProps {
  kpi: string;
  value: number | null | undefined;
  owner?: MetricOwner;
  period?: string;
  status?: MetricStatus | null;
  coverage?: number | null;
  /** What would feed it, when there is no data yet. */
  hint?: string;
  /** Only for custom KPIs and library rows that bring their own unit. */
  unit?: string;
  /** Write it as a change: "+12 min". */
  signed?: boolean;
  className?: string;
}

export function MetricValue({ kpi, value, owner, period, status, coverage, hint, unit, signed, className }: MetricValueProps) {
  const u = unit ?? definitionOf(kpi).unit;
  const state = statusOf(value, status);
  return (
    <span data-metric={kpi} data-owner={owner?.id} data-period={period} data-status={state} className={className}
      title={tooltipText({ kpi, owner, period, status: state, coverage, hint })}>
      {signed && value != null ? signedMetric(value, u) : formatMetric(value, u)}
    </span>
  );
}
