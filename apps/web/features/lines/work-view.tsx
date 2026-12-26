"use client";
/**
 * Line › Work (brief 143): one list of stops, work orders, PMs due and follow-up actions for this line, filtered by
 * chips (open, mine, this week, by machine). Every row says which machine it belongs to and links to it.
 * Read-only: work orders come from the plant's CMMS and are never written back.
 */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer, Chip, Details, PageQuestion } from "@/components/ui/page-parts";
import { Badge, Button, ButtonLink, EmptyState, Select } from "@/components/ui/primitives";
import { AreaFilter, useScopeText } from "@/features/line-areas/area-filter";
import { useLineArea } from "@/features/line-areas/use-line-area";
import { listIncidents, openActionItems } from "@/features/incidents/api";
import { newIncidentHref } from "@/features/incidents/logic";
import { usePersona } from "@/features/personas/persona-provider";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listTasks } from "@/features/pm/api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import { API_CONFIGURED } from "@/lib/api";
import type { LineCtx } from "./line-frame";
import { FirstDayEmpty } from "@/features/onboarding/first-day-empty";
import { LineTabs } from "./line-tabs";
import { LinePmRollup } from "./pm-rollup";
import { buildWorkList, chipCounts, DEFAULT_WORK_FILTER, filterWork, WORK_KIND_LABEL, workAnswer, type WorkFilter, type WorkItem } from "./work-list";

const enc = encodeURIComponent;
/** Offline demo: the sample stops are assigned to "you" under this id (features/incidents/mock.ts). */
const DEMO_ME = "mock-user-you";

const KIND_TONE: Record<WorkItem["kind"], "danger" | "neutral" | "accent" | "info"> = { stop: "danger", work_order: "neutral", pm: "accent", action: "info" };

export function WorkPage({ line, plant, machines }: LineCtx) {
  const { profile } = usePersona();
  const me = API_CONFIGURED ? profile?.user_id ?? null : DEMO_ME;
  const [filter, setFilter] = useState<WorkFilter>(DEFAULT_WORK_FILTER);
  const today = new Date();
  const ids = machines?.map((m) => m.id).join(",") ?? null;
  const work = useLoad(async () => {
    if (!machines) return null;
    const soft = <T,>(p: Promise<T>, empty: T) => p.catch(() => empty);
    const [incidents, orders, tasks, actions] = await Promise.all([
      soft(listIncidents({}).then((p) => p.items), []),
      Promise.all(machines.map((m) => soft(listMachineWorkOrders(m.id).then((w) => w.map((o) => ({ ...o, machine_id: o.machine_id ?? m.id }))), []))),
      soft(listTasks(line.id), []),
      Promise.all(machines.map((m) => soft(openActionItems(m.id), []))),
    ]);
    // A CMMS export can list one work order under several machines: keep the first.
    const seen = new Set<string>();
    const workOrders = orders.flat().filter((o) => (seen.has(o.id) ? false : (seen.add(o.id), true)));
    return buildWorkList({ lineId: line.id, machines, incidents, workOrders, pms: tasks, actions: actions.flat(), today: new Date() });
  }, [line.id, ids]);

  const areas = useLineArea(line.id);
  const { scope } = areas;
  const scopeText = useScopeText();
  const only = scope ? scopeText(scope) : null;
  const all = (work.data ?? []).filter((i) => !scope || scope.holds(i.machineId));
  // A machine picked before the area changed may not be in it any more.
  const machineId = filter.machineId && scope && !scope.holds(filter.machineId) ? null : filter.machineId;
  const shown = filterWork(all, { ...filter, machineId }, me, today);
  const counts = chipCounts(all, { ...filter, machineId }, me, today);
  const toggle = (k: "open" | "mine" | "thisWeek") => setFilter((f) => ({ ...f, [k]: !f[k] }));
  return (
    <>
      <PageQuestion context={<>{plant.name} · {line.name}</>} question={`What needs doing on ${line.name}?`}
        action={<ButtonLink href={newIncidentHref({})} variant="primary">Log a stop</ButtonLink>} />
      <LineTabs lineId={line.id} />
      <AreaFilter state={areas} />
      {work.data ? <Answer tone={all.some((i) => i.open && i.kind === "stop") ? "bad" : "neutral"}>{only ? `${only}: ` : ""}{workAnswer(all)}</Answer>
        : <div className="mb-4 h-16 rounded-lg bg-surface-sunken" />}

      <div className="mb-3 flex flex-wrap items-center gap-2" role="group" aria-label="Filter the work">
        {only && <span className="w-full text-sm text-ink-muted">{only}</span>}
        <Chip on={filter.open} onClick={() => toggle("open")} count={work.data ? counts.open : null}>Open</Chip>
        <Chip on={filter.mine} onClick={() => toggle("mine")} count={work.data ? counts.mine : null}>Mine</Chip>
        <Chip on={filter.thisWeek} onClick={() => toggle("thisWeek")} count={work.data ? counts.thisWeek : null}>This week</Chip>
        <label className="flex items-center gap-2 text-sm text-ink-muted">
          <span className="sr-only">Machine</span>
          <Select aria-label="Machine" className="h-10 w-48 md:h-8" value={machineId ?? ""} onChange={(e) => setFilter((f) => ({ ...f, machineId: e.target.value || null }))}>
            <option value="">All machines</option>
            {(machines ?? []).filter((m) => !scope || scope.holds(m.id)).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </Select>
        </label>
      </div>

      <section aria-label="Work on this line" className="mb-5 rounded-lg border border-line bg-surface shadow-card">
        {work.error != null ? <div className="p-4"><ErrorNotice error={work.error} /></div> : !work.data ? <div className="p-4"><SkeletonRows rows={5} label="Loading the work" /></div>
          : shown.length === 0 ? (
            <div className="p-4">
              {!all.length ? <FirstDayEmpty kind="work_orders" lineId={line.id} /> : <EmptyState title="Nothing matches these filters"
                body="Turn a chip off to see more."
                action={<Button onClick={() => setFilter({ ...DEFAULT_WORK_FILTER, open: false })}>Show everything</Button>} />}
            </div>
          ) : (
            <ul className="divide-y divide-line">
              {shown.map((i) => (
                <li key={i.key} className="flex flex-col gap-1 px-4 py-2.5 sm:flex-row sm:items-center sm:justify-between">
                  <span className="min-w-0">
                    <span className="flex flex-wrap items-center gap-2">
                      <Badge tone={i.open ? KIND_TONE[i.kind] : "neutral"}>{WORK_KIND_LABEL[i.kind]}</Badge>
                      <Link href={i.href} className="text-sm font-medium text-ink hover:underline">{i.title}</Link>
                    </span>
                    {i.detail && <span className="mt-0.5 block text-xs text-ink-muted">{i.detail}{i.open ? "" : " · closed"}</span>}
                  </span>
                  {i.machineId && (
                    <Link href={`/machines/${enc(i.machineId)}`} className="shrink-0 text-xs text-ink-muted hover:text-ink hover:underline">
                      {line.name} › {i.machineName ?? "Machine"}
                    </Link>
                  )}
                </li>
              ))}
            </ul>
          )}
      </section>

      {machines && machines.length > 0 && (
        <Details summary="PMs by machine" hint="overdue, due today and due this week on each machine's PM plan">
          <LinePmRollup lineId={line.id} machines={machines.map((m) => ({ id: m.id, name: m.name }))} />
        </Details>
      )}
    </>
  );
}
