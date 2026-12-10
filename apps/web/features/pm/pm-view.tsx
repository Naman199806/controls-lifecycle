"use client";
/** The line's PM optimiser (brief 94): reliability per machine, then Recommendations | PM tasks | PFMEA.
 *  Fixed rules decide (rules.reliability, rules.pfmea); AI only reads manuals; a person accepts. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Stat, cx } from "@/components/ui/primitives";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { PmAuditPanel } from "@/features/pm-audit/pm-audit-panel";
import { getLinePm, listPfmea, listRecommendations, listTasks } from "./api";
import { PM_VIEWS, lineTiles, type PmView } from "./logic";
import { PfmeaPanel } from "./pfmea-panel";
import { RecommendationsPanel } from "./recommendations-panel";
import { ReliabilityTable } from "./reliability-table";
import { TasksPanel } from "./tasks-panel";
import type { PfmeaItem, PmRecommendation, PmTask } from "./types";

const TAB = "-mb-px inline-flex h-10 items-center gap-1.5 whitespace-nowrap border-b-2 px-3 text-sm font-medium md:h-9";

/** `machineId` (brief 104): the same view narrowed to one machine, for Machine › Maintenance › PM plan. The rules
 *  and actions stay line-wide (the analysis reads the whole line's history); only what is shown is filtered. */
export function PmLineView({ lineId, view, machineId }: { lineId: string; view: PmView; machineId?: string }) {
  const mine = <T extends { machine_id: string | null }>(xs: T[]) => (machineId ? xs.filter((x) => x.machine_id === machineId) : xs);
  const overview = useLoad(async () => {
    const o = await getLinePm(lineId);
    return machineId ? { ...o, machines: o.machines.filter((m) => m.machine_id === machineId) } : o;
  }, [lineId, machineId]);
  const recs = useLoad(async () => mine(await listRecommendations(lineId)), [lineId, machineId]);
  const tasks = useLoad(async () => mine(await listTasks(lineId)), [lineId, machineId]);
  const pfmea = useLoad(async () => {
    const p = await listPfmea(lineId);
    return machineId ? { ...p, items: mine(p.items) } : p;
  }, [lineId, machineId]);
  const [recEdits, setRecEdits] = useState<Record<string, PmRecommendation>>({});
  const [taskEdits, setTaskEdits] = useState<Record<string, PmTask>>({});
  const [rowEdits, setRowEdits] = useState<Record<string, PfmeaItem>>({});
  const reloadAll = () => { setRecEdits({}); setTaskEdits({}); setRowEdits({}); overview.reload(); recs.reload(); tasks.reload(); pfmea.reload(); };

  const counts: Record<PmView, number | null> = {
    recommendations: recs.data ? recs.data.map((r) => recEdits[r.id] ?? r).filter((r) => r.status === "proposed").length : null,
    tasks: tasks.data ? tasks.data.map((t) => taskEdits[t.id] ?? t).filter((t) => t.status === "suggested").length : null,
    pfmea: pfmea.data ? pfmea.data.items.length : null,
    audit: null,
  };
  const base = machineId ? `/machines/${encodeURIComponent(machineId)}/pm` : `/lines/${encodeURIComponent(lineId)}/pm`;
  const href = (v: PmView) => `${base}${v === "recommendations" ? "" : `?view=${v}`}`;

  return (
    <div className="space-y-6">
      {overview.error != null ? <ErrorNotice error={overview.error} />
        : !overview.data ? <SkeletonRows rows={3} label="Loading reliability" />
        : (
          <>
            {!machineId && <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
              {lineTiles(overview.data).map((t) => <Stat key={t.label} label={t.label} value={t.value} hint={t.hint} tone={t.tone} />)}
            </div>}
            <section aria-labelledby="pm-rel">
              <h2 id="pm-rel" className="mb-2 text-sm font-semibold text-ink">{machineId ? "Reliability" : "Reliability by machine"} · last 12 months</h2>
              {overview.data.machines.length === 0
                ? <p className="text-sm text-ink-muted">No machines on this line yet.</p>
                : <ReliabilityTable machines={overview.data.machines} />}
              <p className="mt-2 text-xs text-ink-faint">Failures are incidents and corrective work orders. Below 2 failures there is no MTBF and below 5 intervals no failure pattern: the page says “not enough data” instead of a number.</p>
            </section>
          </>
        )}
      <nav aria-label="PM sections" className="flex gap-1 overflow-x-auto border-b border-line">
        {PM_VIEWS.map((v) => {
          const on = v.key === view;
          const n = counts[v.key];
          return (
            <Link key={v.key} href={href(v.key)} aria-current={on ? "page" : undefined} scroll={false}
              className={cx(TAB, on ? "border-accent text-ink" : "border-transparent text-ink-muted hover:text-ink")}>
              {v.label}
              {n != null && n > 0 && <span className="rounded-full bg-surface-sunken px-1.5 text-xs tabular-nums text-ink-muted">{n}</span>}
            </Link>
          );
        })}
      </nav>
      {view === "recommendations" && (recs.error != null ? <ErrorNotice error={recs.error} />
        : !recs.data ? <SkeletonRows rows={4} label="Loading recommendations" />
        : <RecommendationsPanel lineId={lineId} items={recs.data.map((r) => recEdits[r.id] ?? r)}
            note={overview.data?.note ?? ""} onAnalysed={reloadAll}
            onChange={(r) => setRecEdits((e) => ({ ...e, [r.id]: r }))} />)}
      {view === "tasks" && (tasks.error != null ? <ErrorNotice error={tasks.error} />
        : !tasks.data ? <SkeletonRows rows={4} label="Loading PM tasks" />
        : <TasksPanel lineId={lineId} tasks={tasks.data.map((t) => taskEdits[t.id] ?? t)} onImported={reloadAll}
            onChange={(t) => setTaskEdits((e) => ({ ...e, [t.id]: t }))} />)}
      {view === "pfmea" && (pfmea.error != null ? <ErrorNotice error={pfmea.error} />
        : !pfmea.data ? <SkeletonRows rows={4} label="Loading PFMEA" />
        : <PfmeaPanel lineId={lineId} items={pfmea.data.items.map((i) => rowEdits[i.id] ?? i)} source={pfmea.data.source}
            onProposed={reloadAll} onChange={(i) => setRowEdits((e) => ({ ...e, [i.id]: i }))} />)}
      {view === "audit" && <PmAuditPanel lineId={lineId} machineId={machineId} />}
    </div>
  );
}
