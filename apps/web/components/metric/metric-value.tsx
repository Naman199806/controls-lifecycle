"use client";
/** One KPI number, written the same way on every page. The tooltip gives formula, source, period and data status.
 *  `value` is in the unit of the KPI's definition (percent 0..100: use `fromRatio` for rules.kpi ratios). */
import { Popover } from "@base-ui/react/popover";
import { useEffect, type MouseEvent } from "react";
import { definitionOf } from "@/features/metric-source/definitions";
import { formatMetric, signedMetric } from "@/features/metric-source/format";
import dynamic from "next/dynamic";
/* The explanation renders only once a number is clicked: loaded on demand (first-load budget, docs/perf.md). */
const ExplainPanel = dynamic(() => import("@/features/metric-source/explain-panel").then((m) => m.ExplainPanel), { ssr: false });
import { noteReading } from "@/features/metric-source/readings";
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
  /** What the number covers when that is narrower than the whole owner ("night shift"); used to say why two pages differ. */
  scope?: string;
  /** Click-to-explain (brief 262). On by default; a number with nothing to explain, or inside a control that already
   *  handles clicks, can turn it off. */
  explain?: boolean;
  className?: string;
}

export function MetricValue({ kpi, value, owner, period, status, coverage, hint, unit, signed, scope, explain = true, className }: MetricValueProps) {
  const u = unit ?? definitionOf(kpi).unit;
  const state = statusOf(value, status);
  const text = signed && value != null ? signedMetric(value, u) : formatMetric(value, u);
  const title = tooltipText({ kpi, owner, period, status: state, coverage, hint });
  useEffect(() => {
    if (owner && value != null && Number.isFinite(value)) noteReading({ kpi, ownerId: owner.id, value, period: period ?? "this period", scope, page: window.location.pathname });
  }, [kpi, owner, value, period, scope]);
  if (!explain) return <span data-metric={kpi} data-owner={owner?.id} data-period={period} data-status={state} className={className} title={title}>{text}</span>;
  // A number inside a link or card must not trigger it: the click only opens the explanation.
  const own = (e: MouseEvent) => { e.preventDefault(); e.stopPropagation(); };
  return (
    <Popover.Root>
      <Popover.Trigger nativeButton={false} render={<span role="button" tabIndex={0} />} onClick={own} onKeyDown={(e) => { if (e.key === " ") e.stopPropagation(); }}
        data-metric={kpi} data-owner={owner?.id} data-period={period} data-status={state} data-explainable="" aria-label={`${text}. Explain this number`}
        title={title} className={`cursor-pointer max-md:py-4 underline decoration-dotted decoration-ink-faint underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${className ?? ""}`}>
        {text}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Positioner side="bottom" align="start" sideOffset={4} collisionPadding={8} className="z-50">
          <Popover.Popup data-explain-popover={kpi} onClick={(e) => e.stopPropagation()}
            className="max-h-96 w-80 max-w-full overflow-y-auto rounded-lg border border-line bg-surface p-3 text-left font-normal normal-case tracking-normal text-ink shadow-pop outline-none">
            <ExplainPanel kpi={kpi} value={value} owner={owner} period={period} scope={scope} unit={unit} status={state} coverage={coverage} hint={hint} />
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
