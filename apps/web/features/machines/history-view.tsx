"use client";
/** Machine › Maintenance & history › History (brief 104 addendum): everything that happened to the machine, by date. */
import Link from "next/link";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, EmptyState } from "@/components/ui/primitives";
import { listLineLoto } from "@/features/compliance/api";
import { listIncidents } from "@/features/incidents/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listVersions } from "@/features/plc-changes/api";
import { listTasks } from "@/features/pm/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import { buildHistory, KIND_LABEL, type HistoryKind } from "./history";

const TONE: Record<HistoryKind, "danger" | "neutral" | "info" | "accent" | "success"> = {
  incident: "danger", work_order: "neutral", plc_change: "info", loto: "accent", pm_done: "success",
};

export function MachineHistory({ machineId, lineId }: { machineId: string; lineId: string }) {
  const data = useLoad(async () => {
    const soft = <T,>(p: Promise<T>) => p.catch(() => null);
    const [incidents, workOrders, plcVersions, loto, tasks] = await Promise.all([
      soft(listIncidents({ machineId })), soft(listMachineWorkOrders(machineId)), soft(listVersions(machineId)),
      soft(listLineLoto(lineId)), soft(listTasks(lineId)),
    ]);
    return buildHistory({
      machineId, lineId,
      incidents: incidents?.items, workOrders: workOrders ?? [], plcVersions: plcVersions ?? [],
      loto: (loto?.items ?? []).filter((r) => r.machine_id === machineId),
      pms: (tasks ?? []).filter((t) => t.machine_id === machineId),
    });
  }, [machineId, lineId]);
  if (data.error != null) return <ErrorNotice error={data.error} />;
  if (!data.data) return <SkeletonRows rows={6} label="Loading the machine's history" />;
  if (!data.data.length) return <EmptyState title="Nothing recorded yet" body="Incidents, work orders, PLC changes, lockouts and PMs done appear here as they happen." />;
  return (
    <ol className="relative space-y-3 border-l border-line pl-5" aria-label="Machine history">
      {data.data.map((e, i) => (
        <li key={`${e.kind}-${e.at}-${i}`} className="relative">
          <span aria-hidden className="absolute -left-[25px] top-2 size-2.5 rounded-full border-2 border-surface bg-line-strong" />
          <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
            <time dateTime={e.at} className="tabular-nums">{new Date(e.at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</time>
            <Badge tone={TONE[e.kind]}>{KIND_LABEL[e.kind]}</Badge>
          </div>
          {e.href ? <Link href={e.href} className="mt-0.5 block font-medium text-ink hover:underline">{e.title}</Link> : <p className="mt-0.5 font-medium text-ink">{e.title}</p>}
          {e.detail && <p className="text-xs text-ink-muted">{e.detail}</p>}
        </li>
      ))}
    </ol>
  );
}
