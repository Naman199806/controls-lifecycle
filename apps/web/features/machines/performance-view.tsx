"use client";
/**
 * Machine › Performance › OEE & downtime (brief 104): this machine's OEE and availability, downtime by reason and
 * MTBF / MTTR, picked from the line KPI report (rules.kpi on the API). Links across to Live and Process.
 */
import Link from "next/link";
import { useState } from "react";
import { MetricCard } from "@/components/metric/metric-card";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, EmptyState, Select } from "@/components/ui/primitives";
import { FixesThisMonth } from "@/features/fix-check/fixes-list";
import { getLineKpis } from "@/features/kpis/api";
import { ParetoChart } from "@/features/kpis/charts";
import { windowText } from "@/features/kpis/logic";
import { fromRatio, ratioText } from "@/features/metric-source/format";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import type { Line, Machine } from "@/lib/types";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { getMachineDowntime, reasonLosses } from "./downtime";
import { machinePerformance } from "./performance";
import { machineMore } from "./tabs";

export function MachinePerformanceView({ machine, line }: { machine: Machine; line: Line }) {
  const [days, setDays] = useState(30);
  const kpis = useLoad(async () => {
    const got = await getLineKpis(line.id, line.name, days);
    return { ...got, machineDown: await getMachineDowntime(machine.id, days, got.window.end) };
  }, [machine.id, line.id, line.name, days]);
  const href = Object.fromEntries(machineMore(machine.id, line.id).flatMap((g) => g.items).map((p) => [p.key, p.href]));
  if (kpis.error != null) return <ErrorNotice error={kpis.error} />;
  if (!kpis.data) return <SkeletonRows rows={5} label="Loading KPIs" />;
  const down = kpis.data.machineDown;
  const logged = machinePerformance(kpis.data, machine.id, machine.name);
  const p = down
    ? { ...logged, reasons: reasonLosses(down, machine.name), downtimeMinutes: down.minutes, lineShare: down.line_minutes > 0 ? down.minutes / down.line_minutes : null }
    : logged;
  const rel = p.reliability;
  const empty = !p.oee && !rel && p.reasons.length === 0;
  const owner = { id: machine.id, name: machine.name };
  const period = windowText(kpis.data.window);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-ink-muted">{windowText(kpis.data.window)} · from this line&apos;s live connection or MES exports, read-only</p>
        <label className="flex items-center gap-2 text-sm text-ink-muted">Period
          <Select className="h-10 w-36" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
          </Select>
        </label>
      </div>
      {empty ? (
        <EmptyState title="No KPI data for this machine yet"
          body="Connect this line's MES or PLC (Settings › Integrations), or import a file with its downtime log and production counts. Rows that name this machine show here."
          action={<>
            <Link className="text-sm text-accent-strong hover:underline" href="/settings/integrations">Connect this line&apos;s MES or PLC (Settings › Integrations)</Link>
            <Link className="text-sm text-accent-strong hover:underline" href={`/lines/${encodeURIComponent(line.id)}/kpis`}>Or import a file on the line&apos;s Losses &amp; KPIs</Link>
          </>} />
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
            <MetricCard kpi="oee" value={fromRatio(p.oee?.oee)} owner={owner} period={period} hint={p.oee ? undefined : "Line-level counts only"}>
              {p.oee ? `Availability ${ratioText(p.oee.availability)}` : "Line-level counts only"}
            </MetricCard>
            <MetricCard kpi="downtime_minutes" label="Unplanned downtime" value={p.downtimeMinutes} owner={owner} period={period}
              tone={p.lineShare != null && p.lineShare > 0.4 ? "danger" : undefined}>
              {p.lineShare != null && `${ratioText(p.lineShare)} of the line's downtime`}
              {down && <DowntimeSource down={down} sourceLine={line.id} />}
            </MetricCard>
            <MetricCard kpi="mtbf_minutes" label="MTBF" value={rel?.mtbf_minutes} owner={owner} period={period} hint="Not enough data">
              {rel && `${rel.failures} failures`}
            </MetricCard>
            <MetricCard kpi="mttr" label="MTTR" value={rel?.mttr_minutes} owner={owner} period={period} hint="Not enough data" />
          </div>
          <Card>
            <CardHeader title="Downtime by reason" subtitle="Unplanned stop minutes on this machine, most first" />
            <div className="px-4 py-3">
              {p.reasons.length ? <ParetoChart losses={p.reasons} /> : <p className="text-sm text-ink-muted">No unplanned stops on this machine in this period.</p>}
            </div>
          </Card>
        </>
      )}
      <FixesThisMonth machineId={machine.id} />
      <div className="flex flex-wrap gap-3 text-sm">
        <Link className="text-accent-strong hover:underline" href={href.live}>Live state now</Link>
        <Link className="text-accent-strong hover:underline" href={href.process}>Process parameters</Link>
        <Link className="text-accent-strong hover:underline" href={href.pm}>PM plan for this machine</Link>
      </div>
    </div>
  );
}
