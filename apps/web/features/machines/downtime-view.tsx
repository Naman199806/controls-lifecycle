"use client";
/** Machine › Maintenance & history › Downtime log (brief 104 addendum): this machine's unplanned stops by reason
 *  (rules.kpi from the line's MES exports) and the downtime recorded on its work orders. Read-only. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { EmptyState, Select, Table, Td, Th } from "@/components/ui/primitives";
import { getLineKpis } from "@/features/kpis/api";
import { windowText } from "@/features/kpis/logic";
import { minutesText, ratioText } from "@/features/metric-source/format";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import type { Line, Machine } from "@/lib/types";
import { machinePerformance } from "./performance";

export function MachineDowntime({ machine, line }: { machine: Machine; line: Line }) {
  const [days, setDays] = useState(30);
  const data = useLoad(async () => {
    const [kpis, orders] = await Promise.all([getLineKpis(line.id, line.name, days), listMachineWorkOrders(machine.id).catch(() => [])]);
    return { kpis, orders: orders.filter((o) => (o.downtime_minutes ?? 0) > 0).sort((a, b) => b.opened_at.localeCompare(a.opened_at)).slice(0, 50) };
  }, [machine.id, line.id, line.name, days]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={5} label="Loading downtime" />;
  const p = machinePerformance(data.data.kpis, machine.id, machine.name);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-ink-muted">{windowText(data.data.kpis.window)} · from the line&apos;s MES exports, read-only</p>
        <label className="flex items-center gap-2 text-sm text-ink-muted">Period
          <Select className="h-10 w-36" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option><option value={30}>Last 30 days</option><option value={90}>Last 90 days</option>
          </Select>
        </label>
      </div>
      <section aria-labelledby="dt-reasons" className="space-y-2">
        <h2 id="dt-reasons" className="text-sm font-semibold text-ink">Unplanned stops by reason</h2>
        {p.reasons.length === 0 ? <EmptyState title="No unplanned stops recorded" body="Import the line's downtime log (Add data › MES and downtime)." /> : (
          <Table>
            <thead><tr><Th>Reason</Th><Th className="text-right">Stops</Th><Th className="text-right">Minutes</Th><Th className="text-right">Share</Th></tr></thead>
            <tbody>{p.reasons.map((r) => (
              <tr key={r.key}><Td>{r.reason_text ?? r.label}</Td><Td className="text-right tabular-nums">{r.events}</Td>
                <Td className="text-right tabular-nums">{minutesText(r.minutes)}</Td><Td className="text-right tabular-nums">{ratioText(r.share)}</Td></tr>
            ))}</tbody>
          </Table>
        )}
      </section>
      <section aria-labelledby="dt-wo" className="space-y-2">
        <h2 id="dt-wo" className="text-sm font-semibold text-ink">Downtime on work orders</h2>
        {data.data.orders.length === 0 ? <p className="text-sm text-ink-muted">No work orders with downtime imported for this machine.</p> : (
          <Table>
            <thead><tr><Th>Opened</Th><Th>Work order</Th><Th className="text-right">Minutes down</Th></tr></thead>
            <tbody>{data.data.orders.map((o) => (
              <tr key={o.id}><Td className="tabular-nums">{o.opened_at.slice(0, 10)}</Td><Td>{o.description ?? o.external_id}</Td>
                <Td className="text-right tabular-nums">{minutesText(o.downtime_minutes ?? 0)}</Td></tr>
            ))}</tbody>
          </Table>
        )}
      </section>
    </div>
  );
}
