"use client";
/** Machine › Maintenance & history › Downtime log (brief 104 addendum): this machine's unplanned stops by reason
 *  (rules.kpi from the line's MES exports) and the downtime recorded on its work orders. Read-only. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { DataTable, type Column } from "@/components/ui/data-table";
import { EmptyState, Select } from "@/components/ui/primitives";
import { getLineKpis } from "@/features/kpis/api";
import { windowText } from "@/features/kpis/logic";
import { minutesText, ratioText } from "@/features/metric-source/format";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import type { Line, Machine } from "@/lib/types";
import type { KpiLoss } from "@/features/kpis/types";
import { machinePerformance } from "./performance";

type WorkOrderRow = { id: string; opened_at: string; description?: string | null; external_id: string; downtime_minutes?: number | null };
const REASON_COLUMNS: Column<KpiLoss>[] = [
  { id: "reason", header: "Reason", value: (r) => r.reason_text ?? r.label, pinned: true, phone: 1 },
  { id: "events", header: "Stops", numeric: true, value: (r) => r.events, phone: 2 },
  { id: "minutes", header: "Minutes", numeric: true, value: (r) => r.minutes, phone: 3, cell: (r) => minutesText(r.minutes) },
  { id: "share", header: "Share", numeric: true, value: (r) => r.share, cell: (r) => ratioText(r.share) },
];
const ORDER_COLUMNS: Column<WorkOrderRow>[] = [
  { id: "opened", header: "Opened", date: true, value: (o) => o.opened_at.slice(0, 10), phone: 2 },
  { id: "wo", header: "Work order", value: (o) => o.description ?? o.external_id, phone: 1 },
  { id: "down", header: "Minutes down", numeric: true, value: (o) => o.downtime_minutes ?? 0, phone: 3, cell: (o) => minutesText(o.downtime_minutes ?? 0) },
];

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
          <DataTable<KpiLoss> tableId="machine-downtime-reasons" label="Unplanned stops by reason" noun={{ one: "reason", many: "reasons" }}
            columns={REASON_COLUMNS} rows={p.reasons} rowId={(r) => r.key} defaultSort={{ id: "minutes", dir: "desc" }} maxHeightClass="max-h-[50vh]" />
        )}
      </section>
      <section aria-labelledby="dt-wo" className="space-y-2">
        <h2 id="dt-wo" className="text-sm font-semibold text-ink">Downtime on work orders</h2>
        {data.data.orders.length === 0 ? <p className="text-sm text-ink-muted">No work orders with downtime imported for this machine.</p> : (
          <DataTable<WorkOrderRow> tableId="machine-downtime-orders" label="Downtime on work orders" noun={{ one: "work order", many: "work orders" }}
            columns={ORDER_COLUMNS} rows={data.data.orders} rowId={(o) => o.id} defaultSort={{ id: "opened", dir: "desc" }} maxHeightClass="max-h-[50vh]" />
        )}
      </section>
    </div>
  );
}
