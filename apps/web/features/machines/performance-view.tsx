"use client";
/**
 * Machine › Performance › OEE & downtime (brief 104): this machine's OEE and availability, downtime by reason and
 * MTBF / MTTR, picked from the line KPI report (rules.kpi on the API). Links across to Live and Process.
 */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Card, CardHeader, EmptyState, Select, Stat } from "@/components/ui/primitives";
import { FixesThisMonth } from "@/features/fix-check/fixes-list";
import { getLineKpis } from "@/features/kpis/api";
import { ParetoChart } from "@/features/kpis/charts";
import { formatMinutes, formatPct, windowText } from "@/features/kpis/logic";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import type { Line, Machine } from "@/lib/types";
import { machinePerformance } from "./performance";
import { machineMore } from "./tabs";

export function MachinePerformanceView({ machine, line }: { machine: Machine; line: Line }) {
  const [days, setDays] = useState(30);
  const kpis = useLoad(() => getLineKpis(line.id, line.name, days), [line.id, line.name, days]);
  const href = Object.fromEntries(machineMore(machine.id, line.id).flatMap((g) => g.items).map((p) => [p.key, p.href]));
  if (kpis.error != null) return <ErrorNotice error={kpis.error} />;
  if (!kpis.data) return <SkeletonRows rows={5} label="Loading KPIs" />;
  const p = machinePerformance(kpis.data, machine.id, machine.name);
  const rel = p.reliability;
  const empty = !p.oee && !rel && p.reasons.length === 0;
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
            <Stat label="OEE" value={formatPct(p.oee?.oee)} hint={p.oee ? `Availability ${formatPct(p.oee.availability)}` : "Line-level counts only"} />
            <Stat label="Unplanned downtime" value={formatMinutes(p.downtimeMinutes)}
              hint={p.lineShare != null ? `${formatPct(p.lineShare, 0)} of the line's stops` : undefined} tone={p.lineShare != null && p.lineShare > 0.4 ? "danger" : undefined} />
            <Stat label="MTBF" value={rel?.mtbf_minutes != null ? formatMinutes(rel.mtbf_minutes) : "Not enough data"} hint={rel ? `${rel.failures} failures` : undefined} />
            <Stat label="MTTR" value={rel?.mttr_minutes != null ? formatMinutes(rel.mttr_minutes) : "Not enough data"} />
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
