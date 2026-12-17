"use client";
/** The one-pager's charts, drawn by the chart kit (249). The same components print in the one-pager and the packs. */
import { Bars as KitBars } from "@/components/charts/bars";
import { LineTrend } from "@/components/charts/line-trend";
import { MetricValue } from "@/components/metric/metric-value";
import { fromRatio } from "@/features/metric-source/format";
import type { Bar, TrendPoint } from "./types";

export function Bars({ title, data }: { title: string; data: Bar[] }) {
  return <KitBars title={title} unit="" caption="count" points={data.map((d) => ({ key: d.label, label: d.label, value: d.value }))} />;
}

export function Trend({ title, data }: { title: string; data: TrendPoint[] }) {
  const last = [...data].reverse().find((p) => p.lines != null);
  return (
    <div className="min-w-0 break-inside-avoid">
      <LineTrend title={title} caption="their lines solid, plant dashed" kpi="oee" unit="%"
        series={[
          { key: "lines", label: "Their lines", points: data.map((p) => ({ key: p.label, label: p.label, value: fromRatio(p.lines) })) },
          { key: "plant", label: "Plant", reference: true, points: data.map((p) => ({ key: p.label, label: p.label, value: fromRatio(p.plant) })) },
        ]} />
      {last && <p className="text-xs text-ink-muted">{last.label}: their lines <MetricValue kpi="oee" value={fromRatio(last.lines)} period={last.label} /> · plant <MetricValue kpi="oee" value={fromRatio(last.plant)} period={last.label} /></p>}
    </div>
  );
}
