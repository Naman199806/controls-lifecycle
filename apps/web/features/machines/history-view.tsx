"use client";
/**
 * Machine › History (brief 143): one timeline merging stops, work orders, fixes, PLC changes and part swaps (plus
 * lockouts and PMs done), newest first, filterable by kind. Read-only.
 */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer, Chip } from "@/components/ui/page-parts";
import { Badge, Button, EmptyState } from "@/components/ui/primitives";
import { listLineLoto } from "@/features/compliance/api";
import { listIncidents } from "@/features/incidents/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listVersions } from "@/features/plc-changes/api";
import { listTasks } from "@/features/pm/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import { buildHistory, countByKind, filterHistory, HISTORY_KINDS, KIND_LABEL, type HistoryKind } from "./history";

const TONE: Record<HistoryKind, "danger" | "neutral" | "info" | "accent" | "success"> = {
  incident: "danger", fix: "success", work_order: "neutral", part_swap: "accent", plc_change: "info", loto: "neutral", pm_done: "neutral",
};

const PLURAL: Record<HistoryKind, string> = {
  incident: "Stops", fix: "Fixes", work_order: "Work orders", part_swap: "Part swaps", plc_change: "PLC changes", loto: "Lockouts", pm_done: "PMs done",
};

export function MachineHistory({ machineId, lineId }: { machineId: string; lineId: string }) {
  const [kinds, setKinds] = useState<Set<HistoryKind>>(new Set());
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
  if (!data.data.length) {
    return <EmptyState title="Nothing recorded yet" body="Stops, work orders, fixes, PLC changes and part swaps appear here as they happen. Import the machine's work orders to fill in the past."
      action={<Link className="text-sm text-accent-strong underline" href="/add-data">Import work orders</Link>} />;
  }
  const counts = countByKind(data.data);
  const shown = filterHistory(data.data, kinds);
  const last = data.data[0];
  const toggle = (k: HistoryKind) => setKinds((s) => { const n = new Set(s); if (n.has(k)) n.delete(k); else n.add(k); return n; });
  return (
    <div>
      <Answer source={`${data.data.length} events on record.`}>
        Last: {KIND_LABEL[last.kind].toLowerCase()} on {new Date(last.at).toLocaleDateString("en-US", { dateStyle: "medium" })}, {last.title}.
      </Answer>
      <div className="mb-4 flex flex-wrap items-center gap-2" role="group" aria-label="Show only">
        {HISTORY_KINDS.filter((k) => counts[k] > 0).map((k) => <Chip key={k} on={kinds.has(k)} onClick={() => toggle(k)} count={counts[k]}>{PLURAL[k]}</Chip>)}
        {kinds.size > 0 && <Button size="sm" variant="ghost" onClick={() => setKinds(new Set())}>Show all</Button>}
      </div>
      <ol className="relative space-y-3 border-l border-line pl-5" aria-label="Machine history">
        {shown.map((e, i) => (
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
    </div>
  );
}
