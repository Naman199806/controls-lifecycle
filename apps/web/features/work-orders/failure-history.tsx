"use client";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, ButtonLink, Card, CardHeader, EmptyState, Skeleton, Stat, Table, Td, Th } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { listDeviceWorkOrders, listMachineWorkOrders } from "./api";
import { FAILURE_WINDOW_MONTHS, failureSummary, formatDate, formatDowntime, provenance, sortHistory, TYPE_LABELS } from "./logic";
import type { WorkOrder } from "./types";
import { PartChip } from "@/components/parts/part-chip";

const TYPE_TONE = { corrective: "danger", preventive: "neutral", inspection: "info", other: "neutral" } as const;

/**
 * "Failure history" for the device page (or a machine): imported CMMS work orders, newest first,
 * with the 24-month failure count and downtime that feed the risk score. Each row cites its file and row.
 * Placement on the device page is listed under the PR's integration notes.
 */
export function FailureHistory({ deviceId, machineId, asOf }: { deviceId?: string; machineId?: string; asOf?: Date }) {
  const load = useLoad<WorkOrder[]>(
    () => (deviceId ? listDeviceWorkOrders(deviceId) : machineId ? listMachineWorkOrders(machineId) : Promise.resolve([])),
    [deviceId ?? null, machineId ?? null],
  );
  const orders = load.data ? sortHistory(load.data) : null;
  const summary = orders ? failureSummary(orders, asOf ?? new Date()) : null;

  return (
    <Card aria-labelledby="failure-history-title">
      <CardHeader
        title={<span id="failure-history-title">Failure history</span>}
        subtitle="Imported from your CMMS exports (read-only copy). Failures in the last 24 months add to the risk score."
      />
      <div className="space-y-3 px-4 py-3">
        {load.error != null ? (
          <ErrorNotice error={load.error} />
        ) : orders === null ? (
          <div className="space-y-2" aria-busy="true" aria-label="Loading failure history">
            <div className="grid grid-cols-2 gap-2 sm:gap-4"><Skeleton className="h-16" /><Skeleton className="h-16" /></div>
            {[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}
          </div>
        ) : orders.length === 0 ? (
          <EmptyState
            title="No work orders yet"
            body="Failure history comes from work orders exported from Maximo, SAP PM, Fiix or any CMMS CSV. Import one to see repairs and downtime here."
            action={<ButtonLink href="/work-orders/import" variant="primary">Import work orders</ButtonLink>}
          />
        ) : (
          <>
            <div className="grid grid-cols-2 gap-2 sm:gap-4">
              <Stat label={`Failures · last ${FAILURE_WINDOW_MONTHS} months`} value={summary!.failures} tone={summary!.failures >= 3 ? "danger" : undefined} />
              <Stat label="Failure downtime" value={formatDowntime(summary!.downtimeMinutes)} />
            </div>
            <HistoryTable orders={orders} />
            <HistoryCards orders={orders} />
          </>
        )}
      </div>
    </Card>
  );
}

function HistoryTable({ orders }: { orders: WorkOrder[] }) {
  return (
    <div className="hidden md:block">
      <Table>
        <thead>
          <tr><Th>Opened</Th><Th>Work order</Th><Th>Type</Th><Th>What happened</Th><Th className="text-right">Downtime</Th><Th>Source</Th></tr>
        </thead>
        <tbody>
          {orders.map((w) => (
            <tr key={w.id}>
              <Td className="whitespace-nowrap tabular-nums">{formatDate(w.opened_at)}</Td>
              <Td><span className="font-mono text-xs">{w.external_id}</span></Td>
              <Td><Badge tone={TYPE_TONE[w.type]}>{TYPE_LABELS[w.type]}</Badge></Td>
              <Td>
                <p className="text-ink">{w.description ?? "No description"}</p>
                {(w.failure_code || w.part_ref) && (
                  <p className="mt-0.5 text-xs text-ink-muted">
                    {w.failure_code && <>Failure code <span className="font-mono">{w.failure_code}</span></>}
                    {w.failure_code && w.part_ref && " · "}
                    {w.part_ref && <>Part <PartChip catalog={w.part_ref} /></>}
                  </p>
                )}
              </Td>
              <Td className="text-right tabular-nums">{formatDowntime(w.downtime_minutes)}</Td>
              <Td className="text-xs text-ink-muted">{provenance(w)}</Td>
            </tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}

function HistoryCards({ orders }: { orders: WorkOrder[] }) {
  return (
    <ul className="space-y-2 md:hidden">
      {orders.map((w) => (
        <li key={w.id} className="rounded-md border border-line px-3 py-2">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-xs text-ink">{w.external_id}</span>
            <Badge tone={TYPE_TONE[w.type]}>{TYPE_LABELS[w.type]}</Badge>
          </div>
          <p className="mt-1 text-sm text-ink">{w.description ?? "No description"}</p>
          <p className="mt-1 text-xs text-ink-muted tabular-nums">
            {formatDate(w.opened_at)} · Downtime {formatDowntime(w.downtime_minutes)}
            {w.failure_code && <> · <span className="font-mono">{w.failure_code}</span></>}
          </p>
          {w.part_ref && <p className="mt-0.5 text-xs text-ink-muted">Part <PartChip catalog={w.part_ref} /></p>}
          <p className="mt-1 text-xs text-ink-faint">{provenance(w)}</p>
        </li>
      ))}
    </ul>
  );
}
