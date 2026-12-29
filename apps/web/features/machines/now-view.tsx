"use client";
/**
 * Machine › Now (brief 143): "Is this machine running, and what needs doing?" answered first. Status now, stops on
 * this machine over 30 days as one small chart, its open work, and "Ask about this machine" with cited answers
 * (the line assistant, scoped to this machine by the question; labelled as an AI suggestion that needs review).
 * Devices, risk and the replacement check moved to Parts and documents › PLC program. Read-only.
 */
import { minutesText } from "@/features/metric-source/format";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Menu } from "@/components/ui/menu";
import { Answer, Details, KeyNumber, KeyNumbers, PageQuestion, StatusDot, type DotState } from "@/components/ui/page-parts";
import { Badge, Button, ButtonLink, Input, Skeleton } from "@/components/ui/primitives";
import { CopyRackloreLink } from "@/features/embed/copy-link";
import { LastTimePanel } from "@/features/fault-history/last-time-panel";
import { RepeatFaultsView } from "@/features/fault-history/repeat-view";
import { listIncidents, openActionItems } from "@/features/incidents/api";
import { newIncidentHref } from "@/features/incidents/logic";
import { askLine } from "@/features/line-assistant/api";
import { AnswerView } from "@/features/line-assistant/ask-view";
import { MAX_QUESTION } from "@/features/line-assistant/logic";
import type { LineAnswer } from "@/features/line-assistant/types";
import { ModelCard } from "@/features/machine-models/model-card";
import { MachineLineMain } from "@/features/line-members/machine-line-main";
import { buildWorkList, WORK_KIND_LABEL } from "@/features/lines/work-list";
import { getLineLive } from "@/features/live/api";
import type { LiveState } from "@/features/live/types";
import { listMachines } from "@/features/plants/api";
import { CategoryLabel } from "@/features/plants/category-icon";
import { categoryOf } from "@/features/plants/equipment";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { listTasks } from "@/features/pm/api";
import { UsageDue } from "@/features/usage-meters/usage-due";
import { reportPagePath } from "@/features/reports/report-url";
import { MachineRiskCard } from "@/features/risk/machine-risk-card";
import { getOwnRisk, refreshOwnRisk, type OwnRisk } from "@/features/risk/machine-risk-api";
import { listMachineWorkOrders } from "@/features/work-orders/api";
import type { Line, Machine } from "@/lib/types";
import { machineHubLinks } from "./hub-links";
import { KeyFactsOnHome } from "@/features/line-book/key-facts";
import { MachineTabs } from "./machine-tabs";
import { DowntimeSource } from "@/components/metric/downtime-source";
import { getMachineDowntime } from "./downtime";
import { stopsPerDay, type StopSeries } from "./stops";

const enc = encodeURIComponent;
const DOT: Record<LiveState, DotState> = { running: "running", stopped: "stopped", faulted: "stopped", idle: "idle", unknown: "unknown" };

export function MachineNowPage({ machine, line }: { machine: Machine; line: Line }) {
  const m = `/machines/${enc(machine.id)}`;
  const live = useLoad(async () => {
    const siblings = await listMachines(line.id).catch(() => [machine]);
    const l = await getLineLive(line.id, line.name, 0, siblings.map((x) => ({ id: x.id, name: x.name })));
    return { m: l.machines.find((x) => x.id === machine.id) ?? null };
  }, [machine.id, line.id, line.name]);
  const data = useLoad(async () => {
    const soft = <T,>(p: Promise<T>, empty: T) => p.catch(() => empty);
    const [down, incidents, workOrders, tasks, actions] = await Promise.all([
      getMachineDowntime(machine.id, 30),
      soft(listIncidents({ machineId: machine.id }).then((p) => p.items), []),
      soft(listMachineWorkOrders(machine.id).then((w) => w.map((o) => ({ ...o, machine_id: o.machine_id ?? machine.id }))), []),
      soft(listTasks(line.id), []),
      soft(openActionItems(machine.id), []),
    ]);
    const today = new Date();
    return {
      down,
      stops: down
        ? { days: down.days, stops: down.stops, minutes: Math.round(down.minutes), since: down.days[0]?.day ?? "", until: down.days[down.days.length - 1]?.day ?? "" }
        : stopsPerDay({ workOrders, incidents }, today),
      work: buildWorkList({ lineId: line.id, machines: [machine], incidents, workOrders, pms: tasks, actions, today }).filter((i) => i.open),
    };
  }, [machine.id, line.id]);

  const lm = live.data?.m ?? null;
  const state = lm ? DOT[lm.state] ?? "unknown" : "unknown";
  const statusText = lm ? `${lm.state_label}${lm.stale ? " (signal is stale)" : ""}` : live.error != null || live.data ? "No live signal" : null;
  const s = data.data?.stops;
  return (
    <>
      <PageQuestion context={<span className="inline-flex flex-wrap items-center gap-1">{line.name} › {machine.name} · <CategoryLabel category={categoryOf(machine)} /></span>}
        question={`Is ${machine.name} running, and what needs doing?`}
        action={<ButtonLink href={newIncidentHref({ machineId: machine.id, source: "machine" })} variant="primary">Log a stop</ButtonLink>}
        secondary={<Menu label="More actions" align="end" buttonLabel={<span className="text-sm">More actions</span>}
          buttonClassName="h-10 border border-line bg-surface px-3 font-medium text-ink shadow-card hover:border-line-strong"
          items={[
            { label: "Upload PLC project", hint: "L5X, AML, CSV", href: `${m}/devices` },
            { label: "Export report", href: reportPagePath("machine", machine.id) },
            { label: "HMI view", href: `/hmi/setup/${enc(machine.id)}` },
            { label: "Get quotes", href: `/sourcing/new?machine=${enc(machine.id)}&line=${enc(line.id)}` },
            { separator: true },
            ...machineHubLinks(machine.id, line.id).map((l) => ({ label: l.label, href: l.href })),
          ]} />} />
      <MachineTabs machineId={machine.id} lineId={line.id} />

      {!s || statusText == null ? <Skeleton className="mb-4 h-16" /> : (
        <Answer tone={state === "stopped" ? "bad" : state === "running" ? "good" : "neutral"}
          source={data.data?.down ? "Stops: this machine's part of the line's downtime, last 30 days." : "Stops: failure work orders from the plant's CMMS and stops logged here, last 30 days."}>
          <StatusDot state={state} label={statusText} />{". "}
          {s.stops === 0 ? "No stops in the last 30 days." : `${s.stops} stop${s.stops === 1 ? "" : "s"} in the last 30 days, ${s.minutes.toLocaleString("en-US")} minutes down.`}
        </Answer>
      )}

      {data.data?.down && <div className="mb-3"><DowntimeSource down={data.data.down} sourceLine={line.id} /></div>}

      {data.data && s && (
        <KeyNumbers label="Last 30 days">
          <KeyNumber label="Stops" period="30 days" value={s.stops} unit={s.stops === 1 ? "stop" : "stops"} />
          <KeyNumber label="Down" period="30 days" value={s.minutes.toLocaleString("en-US")} unit="min" />
          <KeyNumber label="Open work" period="now" value={data.data.work.length} unit={data.data.work.length === 1 ? "item" : "items"} />
        </KeyNumbers>
      )}

      <div className="mb-5 grid items-start gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <section aria-labelledby="stops-chart-h" className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
            <h2 id="stops-chart-h" className="text-sm font-semibold text-ink">Stops per day</h2>
            {data.error != null ? <ErrorNotice error={data.error} /> : !s ? <Skeleton className="mt-2 h-24" /> : <StopsChart s={s} />}
          </section>
          <section aria-labelledby="open-work-h" className="rounded-lg border border-line bg-surface shadow-card">
            <h2 id="open-work-h" className="border-b border-line px-4 py-3 text-sm font-semibold text-ink">Open work</h2>
            {!data.data ? <div className="p-4"><SkeletonRows rows={3} label="Loading open work" /></div> : data.data.work.length === 0 ? (
              <p className="px-4 py-3 text-sm text-ink-muted">Nothing open on this machine. <Link className="text-accent-strong underline" href={`${m}/history`}>See what happened before</Link>.</p>
            ) : (
              <ul className="divide-y divide-line" aria-label="Open work on this machine">
                {data.data.work.map((i) => (
                  <li key={i.key} className="px-4 py-2.5">
                    <span className="flex flex-wrap items-center gap-2">
                      <Badge tone={i.kind === "stop" ? "danger" : "neutral"}>{WORK_KIND_LABEL[i.kind]}</Badge>
                      <Link href={i.href} className="text-sm font-medium text-ink hover:underline">{i.title}</Link>
                    </span>
                    {i.detail && <span className="mt-0.5 block text-xs text-ink-muted">{i.detail}</span>}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
        <AskMachine machine={machine} line={line} />
      </div>

      <LastTimePanel machineId={machine.id} className="mb-5" />
      <div className="mb-5"><RepeatFaultsView lineId={line.id} /></div>

      <UsageDue machineId={machine.id} />
      <KeyFactsOnHome machine={machine.id} />
      <ModelCard machineId={machine.id} machineName={machine.name} />
      <Details hint="the machine's own risk, line main for this machine, the floor link">
        <MachineFacts machine={machine} />
        <MachineLineMain machineId={machine.id} lineId={line.id} />
        <CopyRackloreLink machineId={machine.id} compact />
      </Details>
    </>
  );
}

/** 30 bars, one per day. Text alternative: the busiest day and the total, for screen readers. */
function StopsChart({ s }: { s: StopSeries }) {
  const max = Math.max(1, ...s.days.map((d) => d.stops));
  const busiest = s.days.reduce((a, d) => (d.stops > a.stops ? d : a), s.days[0]);
  const W = 300, H = 80, gap = 2, bw = W / s.days.length - gap;
  return (
    <figure className="mt-2">
      <svg viewBox={`0 0 ${W} ${H + 14}`} className="h-28 w-full" role="img"
        aria-label={s.stops ? `${s.stops} stops from ${s.since} to ${s.until}; the most on ${busiest.day} (${busiest.stops}).` : `No stops from ${s.since} to ${s.until}.`}>
        <line x1={0} x2={W} y1={H} y2={H} className="stroke-line" strokeWidth={1} />
        {s.days.map((d, i) => {
          const h = d.stops ? Math.max(4, (d.stops / max) * (H - 6)) : 0;
          return (
            <rect key={d.day} x={i * (bw + gap)} y={H - h} width={bw} height={h} rx={1.5} className="fill-danger">
              <title>{`${d.day}: ${d.stops} stop${d.stops === 1 ? "" : "s"}, ${minutesText(d.minutes)} down`}</title>
            </rect>
          );
        })}
        <text x={0} y={H + 12} className="fill-ink-muted text-xs">{s.since}</text>
        <text x={W} y={H + 12} textAnchor="end" className="fill-ink-muted text-xs">today</text>
      </svg>
      <figcaption className="text-xs text-ink-muted">Last 30 days, one bar a day. Hover a bar for the minutes down.</figcaption>
    </figure>
  );
}

function AskMachine({ machine, line }: { machine: Machine; line: Line }) {
  const [q, setQ] = useState("");
  const [state, setState] = useState<{ busy: boolean; answer?: LineAnswer; error?: unknown }>({ busy: false });
  async function ask(e: FormEvent) {
    e.preventDefault();
    const text = q.trim().slice(0, MAX_QUESTION);
    if (!text || state.busy) return;
    setState({ busy: true });
    try { setState({ busy: false, answer: await askLine(line.id, `About ${machine.name}: ${text}`) }); }
    catch (error) { setState({ busy: false, error }); }
  }
  return (
    <section aria-labelledby="ask-machine-h" className="rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
      <h2 id="ask-machine-h" className="text-sm font-semibold text-ink">Ask about this machine</h2>
      <p className="mt-0.5 text-xs text-ink-muted">Answers cite the work orders, manuals and notes they come from. AI suggestion · needs review.</p>
      <form onSubmit={(e) => void ask(e)} className="mt-2 flex gap-2">
        <label htmlFor="ask-machine" className="sr-only">Question about {machine.name}</label>
        <Input id="ask-machine" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Why does it keep stopping?" maxLength={MAX_QUESTION} />
        <Button type="submit" variant="secondary" disabled={!q.trim() || state.busy}>{state.busy ? "Asking…" : "Ask"}</Button>
      </form>
      <div className="mt-3">
        {state.error != null && <ErrorNotice error={state.error} />}
        {state.busy && <SkeletonRows rows={3} label="Looking it up" />}
        {state.answer && <AnswerView a={state.answer} />}
      </div>
    </section>
  );
}

function MachineFacts({ machine }: { machine: Machine }) {
  const own = useLoad(() => getOwnRisk(machine), [machine]);
  const [fresh, setFresh] = useState<{ risk?: OwnRisk; error?: unknown; busy: boolean }>({ busy: false });
  async function refresh() {
    setFresh({ busy: true });
    try { setFresh({ risk: await refreshOwnRisk(machine), busy: false }); }
    catch (error) { setFresh({ error, busy: false }); }
  }
  const meta = [
    machine.criticality != null ? `Criticality ${machine.criticality}` : "Criticality not set",
    machine.downtime_cost_per_hour != null ? `downtime $${machine.downtime_cost_per_hour.toLocaleString("en-US")}/h` : null,
  ].filter(Boolean).join(" · ");
  return (
    <div className="space-y-3">
      <p className="text-sm text-ink-muted">{meta}</p>
      <MachineRiskCard machine={machine} risk={fresh.risk ?? own.data ?? null} error={fresh.error ?? own.error ?? null}
        loading={!own.data && own.error == null && !fresh.risk} refreshing={fresh.busy} onRefresh={() => void refresh()} />
    </div>
  );
}
