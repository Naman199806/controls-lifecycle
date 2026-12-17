"use client";
/** The line KPI page's two charts, drawn by the chart kit (249): OEE per day and the loss Pareto. This file only maps
 *  the server's rows onto the kit; every number is the server's and the same numbers are in the "show as table" view. */
import { Pareto } from "@/components/charts";
import { LineTrend } from "@/components/charts/line-trend";
import { fromRatio, ratioText } from "@/features/metric-source/format";
import { useMetricContext } from "@/features/metric-source/use-metric-context";
import { dayLabel } from "./logic";
import type { KpiLoss, KpiOee } from "./types";

const dayMs = (iso: string) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);

/** `lineId` reads the line's OEE goal (225) and draws it as the dashed reference line. */
export function OeeTrendChart({ days, lineId, title = "OEE per day" }: { days: KpiOee[]; lineId?: string; title?: string }) {
  const { goal } = useMetricContext("oee", lineId, Boolean(lineId));
  return (
    <LineTrend title={title} hideTitle kpi="oee" unit="%" goal={goal}
      series={[{
        key: "oee", label: "OEE",
        points: days.map((d) => ({
          key: d.key, label: dayLabel(d.key), t: dayMs(d.key), value: fromRatio(d.oee),
          note: d.oee == null ? undefined : `A ${ratioText(d.availability)} · P ${ratioText(d.performance)} · Q ${ratioText(d.quality)}`,
        })),
      }]} />
  );
}

/** Horizontal bars, biggest loss first, with minutes and cumulative share as text. */
export function ParetoChart({ losses, linkMachines = false, title = "Unplanned downtime" }: { losses: KpiLoss[]; linkMachines?: boolean; title?: string }) {
  return (
    <Pareto title={title} hideTitle unit="min"
      items={losses.map((l) => ({
        key: l.key, label: linkMachines ? l.machine_name ?? l.label : l.label, value: l.minutes, cumulative: l.cumulative_share,
        href: linkMachines ? l.machine_href ?? undefined : undefined, note: `${l.events} stop${l.events === 1 ? "" : "s"}`,
      }))} />
  );
}
