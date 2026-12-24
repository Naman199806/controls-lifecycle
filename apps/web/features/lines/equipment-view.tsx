"use client";
/**
 * Line › Equipment (brief 143): the line's machine tree with a status dot each, and the selected machine beside it
 * (list and detail side by side; stacked on a phone). Plant › Line › Machine › Component: picking a machine shows
 * its components (the devices from its PLC program) and links down to the machine's own tabs. The selection is in
 * the URL (`?machine=`), so it can be shared. Read-only toward plant systems.
 */
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer, Details, PageQuestion, StatusDot, type DotState } from "@/components/ui/page-parts";
import { PartChip } from "@/components/parts/part-chip";
import { ButtonLink, EmptyState, Field, Input, Select, StatusPill, cx } from "@/components/ui/primitives";
import { listIncidents } from "@/features/incidents/api";
import { newIncidentHref } from "@/features/incidents/logic";
import { getLineLive } from "@/features/live/api";
import type { LiveState } from "@/features/live/types";
import { createMachine, listMachineDevices } from "@/features/plants/api";
import { MachineTable } from "@/features/plants/machine-table";
import { NameForm } from "@/features/plants/name-form";
import { loadLineMachines } from "@/features/plants/rollup-load";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import { useLoad } from "@/features/plants/use-load";
import { lifecycleOf } from "@/features/risk/lifecycle";
import { DEMO_LIFECYCLE } from "@/features/risk/lifecycle-source";
import type { Machine } from "@/lib/types";
import { liveSummary } from "./answer";
import { orderTree, type TreeMachine } from "./equipment";
import type { LineCtx } from "./line-frame";
import { LineTabs } from "./line-tabs";
import { Needs } from "@/features/write-access/needs";

const enc = encodeURIComponent;

const DOT: Record<LiveState, DotState> = { running: "running", stopped: "stopped", faulted: "stopped", idle: "idle", unknown: "unknown" };

export function EquipmentPage({ line, plant, machines, machinesError, reloadMachines }: LineCtx) {
  const search = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const ids = machines?.map((m) => m.id).join(",") ?? null;
  const live = useLoad(async () => (machines ? getLineLive(line.id, line.name, 0, machines.map((m) => ({ id: m.id, name: m.name }))) : null), [line.id, line.name, ids]);
  const stops = useLoad(() => listIncidents({ status: ["open", "monitoring"] }).then((p) => p.items).catch(() => []), [line.id]);

  const tree: TreeMachine[] | null = machines ? orderTree(machines.map((m) => {
    const l = live.data?.machines.find((x) => x.id === m.id);
    return {
      id: m.id, name: m.name, state: l ? DOT[l.state] ?? "unknown" : "unknown", stateLabel: l ? l.state_label : "No live signal",
      openStops: (stops.data ?? []).filter((s) => s.machine_id === m.id).length, criticality: m.criticality ?? null,
    };
  })) : null;
  const picked = search?.get("machine") ?? null;
  const selectedId = picked && machines?.some((m) => m.id === picked) ? picked : tree?.[0]?.id ?? null;
  const selected = machines?.find((m) => m.id === selectedId) ?? null;
  const select = (id: string) => router.replace(`${pathname}?machine=${enc(id)}`, { scroll: false });
  const summary = live.data ? liveSummary(live.data.machines) : null;
  // The form lives in a closed section below: an "Add a machine" link on this page must open it, not only move there.
  const [adding, setAdding] = useState(false);

  return (
    <>
      <PageQuestion context={<>{plant.name} · {line.name}</>} question={`Which machines on ${line.name} need attention?`}
        action={<ButtonLink href={newIncidentHref(selected ? { machineId: selected.id, source: "machine" } : {})} variant="primary">Log a stop</ButtonLink>} />
      <LineTabs lineId={line.id} />
      {summary ? <Answer tone={summary.state === "stopped" ? "bad" : summary.state === "running" ? "good" : "neutral"}>{summary.text}.</Answer>
        : <div className="mb-4 h-16 rounded-lg bg-surface-sunken" />}

      {machinesError != null ? <ErrorNotice error={machinesError} /> : !tree ? <SkeletonRows rows={4} label="Loading machines" /> : tree.length === 0 ? (
        <EmptyState title="No machines on this line yet" body="Add the first machine below, then upload its PLC project to list its components."
          action={<ButtonLink href="#add-machine" variant="primary" onClick={() => setAdding(true)}>Add a machine</ButtonLink>} />
      ) : (
        <div className="mb-5 grid items-start gap-4 lg:grid-cols-[minmax(15rem,20rem)_minmax(0,1fr)]">
          <nav aria-label="Machines on this line" className="rounded-lg border border-line bg-surface p-1 shadow-card">
            <ul role="tree" aria-label={`${line.name} equipment`}>
              {tree.map((m) => {
                const on = m.id === selectedId;
                return (
                  <li key={m.id} role="treeitem" aria-selected={on} aria-expanded={on}>
                    <button type="button" onClick={() => select(m.id)}
                      className={cx("flex min-h-11 w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent",
                        on ? "bg-accent-soft font-medium text-ink" : "text-ink hover:bg-surface-sunken")}>
                      <StatusDot state={m.state} label={<span className="truncate">{m.name}</span>} />
                      <span className="shrink-0 text-xs text-ink-muted">{m.openStops ? `${m.openStops} open stop${m.openStops === 1 ? "" : "s"}` : m.stateLabel}</span>
                    </button>
                    {on && <ComponentList machineId={m.id} compact />}
                  </li>
                );
              })}
            </ul>
          </nav>
          {selected && <MachinePanel key={selected.id} machine={selected} row={tree.find((t) => t.id === selected.id)!} />}
        </div>
      )}

      <div className="space-y-3">
        <Needs action="plant_settings.lines" block><AddMachine lineId={line.id} open={adding} onAdded={reloadMachines} /></Needs>
        <Details summary="Lifecycle and spares by machine" hint="devices, end of life and spare coverage per machine">
          <LifecycleTable lineId={line.id} lineName={line.name} />
        </Details>
      </div>
    </>
  );
}

function MachinePanel({ machine, row }: { machine: Machine; row: TreeMachine }) {
  const m = `/machines/${enc(machine.id)}`;
  return (
    <section aria-label={machine.name} className="min-w-0 rounded-lg border border-line bg-surface shadow-card">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-ink">{machine.name}</h2>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-ink-muted">
            <StatusDot state={row.state} label={row.stateLabel} />
            <span>{row.openStops ? `${row.openStops} open stop${row.openStops === 1 ? "" : "s"}` : "No open stops"}</span>
            {machine.criticality != null && <span>Criticality {machine.criticality}</span>}
            {machine.downtime_cost_per_hour != null && <span className="tabular-nums">${machine.downtime_cost_per_hour.toLocaleString("en-US")}/h down</span>}
          </p>
        </div>
        <ButtonLink href={m} variant="secondary" className="shrink-0">Open machine</ButtonLink>
      </div>
      <nav aria-label={`${machine.name} pages`} className="flex flex-wrap gap-x-4 gap-y-1 px-4 py-2 text-sm">
        <Link className="text-accent-strong hover:underline" href={m}>Now</Link>
        <Link className="text-accent-strong hover:underline" href={`${m}/parts`}>Parts and documents</Link>
        <Link className="text-accent-strong hover:underline" href={`${m}/history`}>History</Link>
      </nav>
      <div className="border-t border-line px-4 py-3">
        <h3 className="mb-2 text-xs font-semibold text-ink-muted">Components</h3>
        <ComponentList machineId={machine.id} />
      </div>
    </section>
  );
}

/** The machine's components (devices from its PLC program), worst lifecycle first. Compact: names only, for the tree. */
function ComponentList({ machineId, compact }: { machineId: string; compact?: boolean }) {
  const devices = useLoad(() => listMachineDevices(machineId), [machineId]);
  if (devices.error != null) return compact ? null : <ErrorNotice error={devices.error} />;
  if (!devices.data) return compact ? null : <SkeletonRows rows={3} label="Loading components" />;
  const rank = { discontinued: 0, end_of_life: 1, active_mature: 2, unknown: 3, active: 4 } as Record<string, number>;
  const rows = devices.data.map((d) => ({ d, status: lifecycleOf(d.device.catalog_number, DEMO_LIFECYCLE).status }))
    .sort((a, b) => (rank[a.status] ?? 5) - (rank[b.status] ?? 5) || a.d.device.name.localeCompare(b.d.device.name));
  if (compact) {
    if (!rows.length) return null;
    return (
      <ul role="group" className="mb-1 ml-5 border-l border-line pl-2">
        {rows.slice(0, 6).map(({ d }) => (
          <li key={d.id} role="treeitem" aria-selected={false}>
            <Link href={`/devices/${enc(d.id)}`} className="block truncate rounded px-2 py-1 text-xs text-ink-muted hover:bg-surface-sunken hover:text-ink">{d.device.name}</Link>
          </li>
        ))}
        {rows.length > 6 && <li role="none" className="px-2 py-1 text-xs text-ink-faint">and {rows.length - 6} more</li>}
      </ul>
    );
  }
  if (!rows.length) {
    return <p className="text-sm text-ink-muted">No components listed yet. <Link className="text-accent-strong underline" href={`/machines/${enc(machineId)}/devices`}>Upload the PLC project</Link> to list them.</p>;
  }
  return (
    <ul className="divide-y divide-line" aria-label="Components">
      {rows.map(({ d, status }) => (
        <li key={d.id} className="flex min-w-0 flex-col gap-1 py-2 sm:flex-row sm:items-center sm:justify-between">
          <span className="flex min-w-0 max-w-full flex-wrap items-center gap-2 text-sm">
            <Link href={`/devices/${enc(d.id)}`} className="font-medium text-ink hover:underline">{d.device.name}</Link>
            <PartChip catalog={d.device.catalog_number} href={`/devices/${enc(d.id)}`} />
          </span>
          <StatusPill status={status} />
        </li>
      ))}
    </ul>
  );
}

function AddMachine({ lineId, open: asked, onAdded }: { lineId: string; open: boolean; onAdded: () => void }) {
  const [criticality, setCriticality] = useState("");
  const [downtime, setDowntime] = useState("");
  const [open, setOpen] = useState(false);
  // "Add a machine" links from another page land here with #add-machine: open the form.
  // eslint-disable-next-line react-hooks/set-state-in-effect -- the hash is only known in the browser
  useEffect(() => { if (window.location.hash === "#add-machine") setOpen(true); }, []);
  return (
    <div id="add-machine" className="scroll-mt-20">
      <Details summary="Add a machine" hint="criticality and downtime cost feed the risk score" open={open || asked}>
        <NameForm label="Add machine" placeholder="Filler FL-200" onSubmit={async (name) => {
          await createMachine(lineId, { name, criticality: criticality ? Number(criticality) : null, downtime_cost_per_hour: downtime ? Number(downtime) : null });
          setDowntime(""); setCriticality(""); onAdded();
        }}>
          <div className="w-44">
            <Field label="Criticality">
              <Select className="h-10" value={criticality} onChange={(e) => setCriticality(e.target.value)}>
                <option value="">—</option>
                {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}{n === 5 ? " (line stops)" : n === 1 ? " (low)" : ""}</option>)}
              </Select>
            </Field>
          </div>
          <div className="w-40">
            <Field label="Downtime $/h (optional)">
              <Input className="h-10 tabular-nums" type="number" min={0} step={50} value={downtime} onChange={(e) => setDowntime(e.target.value)} />
            </Field>
          </div>
        </NameForm>
      </Details>
    </div>
  );
}

function LifecycleTable({ lineId, lineName }: { lineId: string; lineName: string }) {
  const rows = useLoad(() => loadLineMachines(lineId), [lineId]);
  if (rows.error != null) return <ErrorNotice error={rows.error} />;
  if (!rows.data) return <SkeletonRows label="Loading machines" />;
  return <MachineTable rows={rows.data} lineName={() => lineName} empty={{ title: "No machines on this line yet", body: "Add one above, then upload its PLC project to list its devices." }} />;
}
