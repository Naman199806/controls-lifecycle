"use client";
/**
 * The walkdown of one machine, phone first (390px is the primary design): cabinets → device cards
 * one at a time → finish. Every action is queued on the phone first and synced when online.
 */
import { useMemo, useState } from "react";
import { Breadcrumbs } from "@/components/ui/breadcrumbs";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, ButtonLink, CatalogNo, EmptyState, PageHeader, Skeleton, Stat, cx } from "@/components/ui/primitives";
import { CheckIcon } from "@/features/ingest/ui";
import { getLine, getMachine, getPlant, listMachineDevices } from "@/features/plants/api";
import { useLoad } from "@/features/plants/use-load";
import { isMockMode, listWalkdowns, loadLocal, saveLocal, setMockOffline, type LocalWalkdown } from "./api";
import { AddDeviceForm } from "./add-device-form";
import { DeviceCard, type Record_ } from "./device-card";
import {
  STATE_LABEL, UNASSIGNED, deviceState, groupByCabinet, latestByDevice, makeObservation, nextUnchecked, progress,
  seenDifference, uuid, type Cabinet,
} from "./logic";
import { SeenComparison } from "./seen-in-walkdown";
import { BigButton, Chevron, ProgressBar, StateBadge, TapList, TapRow } from "./ui";
import { useSync, type SyncStatus } from "./use-sync";

const enc = encodeURIComponent;

type View =
  | { mode: "overview" }
  | { mode: "cabinet"; cabinet: string; index: number }
  | { mode: "add"; cabinet?: string }
  | { mode: "summary" };

function SyncPill({ pending, status, onRetry }: { pending: number; status: SyncStatus; onRetry: () => void }) {
  if (!pending) {
    return <span role="status" className="inline-flex items-center gap-1.5 rounded-full bg-success-soft px-2.5 py-1 text-xs font-medium text-success"><CheckIcon /> All synced</span>;
  }
  return (
    <span role="status" className="inline-flex items-center gap-2">
      <span className={cx("inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium tabular-nums",
        status === "offline" ? "bg-accent-soft text-accent-strong" : "bg-info-soft text-info")}>
        <span aria-hidden className="size-1.5 rounded-full bg-current" />
        {status === "syncing" ? `Syncing ${pending}…` : `${pending} waiting to sync`}
      </span>
      {status !== "syncing" && <Button size="sm" onClick={onRetry}>Sync now</Button>}
    </span>
  );
}

function WalkSkeleton() {
  return (
    <div aria-label="Loading machine" className="space-y-4">
      <Skeleton className="h-4 w-40" /><Skeleton className="h-7 w-56" /><Skeleton className="h-2 w-full" />
      <div className="space-y-2">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-14 w-full" />)}</div>
    </div>
  );
}

function PastWalkdowns({ machineId }: { machineId: string }) {
  const past = useLoad(() => listWalkdowns(machineId), [machineId]);
  if (past.error) return <ErrorNotice error={past.error} />;
  if (!past.data) return <div aria-label="Loading past walkdowns" className="space-y-2"><Skeleton className="h-12 w-full" /><Skeleton className="h-12 w-full" /></div>;
  if (!past.data.length) {
    return <p className="rounded-lg border border-dashed border-line-strong bg-surface px-4 py-3 text-sm text-ink-muted">No walkdowns of this machine yet. Start one to record what is really in the cabinets.</p>;
  }
  return (
    <ul aria-label="Past walkdowns" className="divide-y divide-line rounded-lg border border-line bg-surface">
      {past.data.map((w) => (
        <li key={w.id} className="flex items-center justify-between gap-2 px-4 py-2.5 text-sm">
          <span className="text-ink">{new Date(w.started_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}</span>
          <span className="flex items-center gap-2 text-xs text-ink-muted">
            <span className="tabular-nums">{w.observation_count} observations</span>
            <Badge tone={w.status === "finished" ? "success" : "accent"}>{w.status === "finished" ? "Finished" : "Open"}</Badge>
          </span>
        </li>
      ))}
    </ul>
  );
}

export function MachineWalkdown({ machineId }: { machineId: string }) {
  const ctx = useLoad(async () => {
    const machine = await getMachine(machineId);
    const line = await getLine(machine.line_id).catch(() => null);
    const plant = line ? await getPlant(line.plant_id).catch(() => null) : null;
    return { machine, line, plant };
  }, [machineId]);
  const devices = useLoad(() => listMachineDevices(machineId), [machineId]);
  const sync = useSync();
  const [local, setLocal] = useState<LocalWalkdown | null>(() => (typeof window === "undefined" ? null : loadLocal()[machineId] ?? null));
  const [view, setView] = useState<View>(() => (local?.finished ? { mode: "overview" } : { mode: "overview" }));
  const [flash, setFlash] = useState<string | null>(null);
  const [simOffline, setSimOffline] = useState(false);

  const list = useMemo(() => devices.data ?? [], [devices.data]);
  const observations = useMemo(() => local?.observations ?? [], [local]);
  const latest = useMemo(() => latestByDevice(observations), [observations]);
  const cabinets = useMemo(() => groupByCabinet(list, observations), [list, observations]);
  const prog = progress(list, observations);
  const added = observations.filter((o) => o.kind === "add_device");

  if (ctx.error) return <ErrorNotice error={ctx.error} />;
  if (!ctx.data) return <WalkSkeleton />;
  const { machine, line, plant } = ctx.data;

  function persist(next: LocalWalkdown) {
    const all = loadLocal();
    all[machineId] = next;
    saveLocal(all);
    setLocal(next);
  }

  function start() {
    const w: LocalWalkdown = { id: uuid(), machineId, machineName: machine.name, startedAt: new Date().toISOString(), finished: false, observations: [] };
    persist(w);
    sync.add([{ type: "start", walkdownId: w.id, machineId }]);
    setFlash(null);
    setView({ mode: "overview" });
  }

  const record: Record_ = (kind, fields = {}, opts = {}) => {
    if (!local || local.finished) return;
    const o = makeObservation(kind, fields);
    const next = { ...local, observations: [...local.observations, o] };
    persist(next);
    sync.add([{ type: "observe", walkdownId: local.id, observation: o }]);
    const dev = list.find((d) => d.id === o.device_id);
    const what = kind === "confirm" ? "Confirmed" : kind === "missing" ? "Marked missing" : kind === "wrong_part" ? "Wrong part saved for"
      : kind === "spares" ? "Spares count saved for" : kind === "note" ? "Note saved for" : kind === "nameplate" ? "AI reading saved for" : "Added";
    setFlash(`${what} ${dev?.device.name ?? o.device_name ?? "device"}`);
    if (opts.advance && view.mode === "cabinet") {
      const cab = cabinets.find((c) => c.name === view.cabinet);
      if (cab) {
        const lat = latestByDevice(next.observations);
        const j = nextUnchecked(cab.devices, lat, view.index);
        if (j === -1) { setView({ mode: "overview" }); setFlash(`Cabinet ${cab.name} done`); }
        else setView({ mode: "cabinet", cabinet: cab.name, index: j });
      }
    }
  };

  function finish() {
    if (!local) return;
    persist({ ...local, finished: true });
    sync.add([{ type: "finish", walkdownId: local.id }]);
    setView({ mode: "summary" });
    setFlash(null);
  }

  const crumbs = [
    { label: "Walkdown", href: "/walkdown" },
    ...(plant ? [{ label: plant.name, href: `/walkdown?plant=${enc(plant.id)}` }] : []),
    ...(line && plant ? [{ label: line.name, href: `/walkdown?plant=${enc(plant.id)}&line=${enc(line.id)}` }] : []),
    { label: machine.name },
  ];

  const header = (
    <>
      <Breadcrumbs items={crumbs} />
      <PageHeader title={machine.name} description={[line?.name, plant?.name].filter(Boolean).join(" · ") || undefined}
        actions={local ? <SyncPill pending={sync.pending} status={sync.status} onRetry={() => void sync.sync()} /> : undefined} />
    </>
  );

  const rejected = sync.rejected.length > 0 && (
    <div role="alert" className="rounded-lg border border-danger/40 bg-danger-soft px-4 py-3 text-sm text-danger">
      <p className="font-medium">{sync.rejected.reduce((n, r) => n + r.ops.length, 0)} queued changes were not accepted</p>
      <p className="mt-0.5 text-xs text-ink-muted">{sync.rejected[0].error}{sync.rejected[0].code ? ` · ${sync.rejected[0].code}` : ""}</p>
      <Button size="sm" className="mt-2" onClick={sync.dismissRejected}>Dismiss</Button>
    </div>
  );

  // ----- Not started (or the last one finished and was closed): the start screen -----
  if (!local || (local.finished && view.mode !== "summary")) {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        {header}
        {devices.error ? <ErrorNotice error={devices.error} /> : !devices.data ? (
          <div aria-label="Loading devices" className="grid grid-cols-2 gap-3"><Skeleton className="h-20" /><Skeleton className="h-20" /></div>
        ) : (
          <div className="grid grid-cols-2 gap-3">
            <Stat label="Devices from PLC file" value={list.length} hint={list.length ? undefined : "None yet"} />
            <Stat label="Cabinets" value={groupByCabinet(list).length} hint={groupByCabinet(list).some((c) => c.name === UNASSIGNED) ? "Includes Unassigned" : undefined} />
          </div>
        )}
        {devices.data && !list.length && (
          <p className="rounded-md border border-info/30 bg-info-soft px-3 py-2 text-sm text-ink">This machine has no PLC data. Start a walkdown and use Add device for each part you find.</p>
        )}
        <BigButton tone="primary" onClick={start} disabled={!devices.data && !devices.error}>Start walkdown</BigButton>
        <p className="text-xs text-ink-muted">Works without signal. What you record is kept on this phone and synced when you are back online. It never changes the imported PLC data.</p>
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-ink">Past walkdowns</h2>
          <PastWalkdowns machineId={machineId} />
        </section>
      </div>
    );
  }

  // ----- Summary after finish -----
  if (view.mode === "summary") {
    const diffs = list.map((d) => ({ d, diff: seenDifference(d.device, observations.filter((o) => o.device_id === d.id)) }))
      .filter((x) => x.diff);
    return (
      <div className="mx-auto max-w-xl space-y-4">
        {header}
        <div role="status" className="flex items-start gap-2 rounded-md border border-success/30 bg-success-soft px-3 py-2 text-sm text-ink">
          <span className="mt-0.5 text-success"><CheckIcon className="size-4" /></span>
          <span>Walkdown finished. {sync.pending ? `${sync.pending} changes will sync when you are back online.` : "Everything is synced."}</span>
        </div>
        <div className="grid grid-cols-2 gap-3">
          <Stat label="Checked" value={`${prog.checked}/${prog.total}`} />
          <Stat label="Wrong part" value={prog.wrong} tone={prog.wrong ? "accent" : undefined} />
          <Stat label="Missing" value={prog.missing} tone={prog.missing ? "danger" : undefined} />
          <Stat label="Added" value={added.length} />
        </div>
        <section className="space-y-2">
          <h2 className="text-sm font-semibold text-ink">Differences from the PLC file</h2>
          {diffs.length === 0 ? (
            <p className="rounded-lg border border-dashed border-line-strong bg-surface px-4 py-3 text-sm text-ink-muted">What you saw matches the PLC file for every device you checked.</p>
          ) : diffs.map(({ d, diff }) => (
            <div key={d.id} className="space-y-2 rounded-lg border border-line bg-surface px-4 py-3 shadow-card">
              <p className="text-sm font-medium text-ink">{d.device.name}</p>
              <SeenComparison plc={d.device} diff={diff!} />
            </div>
          ))}
          {added.map((o) => (
            <div key={o.id} className="flex items-center justify-between gap-2 rounded-lg border border-line bg-surface px-4 py-3 text-sm shadow-card">
              <span className="min-w-0"><span className="block truncate font-medium text-ink">{o.device_name}</span><span className="text-xs text-ink-muted">Added · {o.cabinet || UNASSIGNED}</span></span>
              <CatalogNo>{o.seen_catalog_number}</CatalogNo>
            </div>
          ))}
        </section>
        {rejected}
        <div className="grid gap-2 sm:grid-cols-2">
          <BigButton onClick={() => setView({ mode: "overview" })}>Done</BigButton>
          <ButtonLink href={line && plant ? `/walkdown?plant=${enc(plant.id)}&line=${enc(line.id)}` : "/walkdown"} variant="primary" className="min-h-14 text-base">Next machine</ButtonLink>
        </div>
      </div>
    );
  }

  const mock = isMockMode() && (
    <label className="flex min-h-10 items-center gap-2 text-xs text-ink-muted">
      <input type="checkbox" className="size-4 accent-[var(--color-accent)]" checked={simOffline}
        onChange={(e) => { setSimOffline(e.target.checked); setMockOffline(e.target.checked); if (!e.target.checked) void sync.sync(); }} />
      Mock mode: simulate no signal
    </label>
  );

  // ----- Add device -----
  if (view.mode === "add") {
    return (
      <div className="mx-auto max-w-xl space-y-4">
        {header}
        <AddDeviceForm cabinets={cabinets.map((c) => c.name).filter((n) => n !== UNASSIGNED)} initialCabinet={view.cabinet}
          onCancel={() => setView({ mode: "overview" })}
          onAdd={(fields) => { record("add_device", fields); setView({ mode: "overview" }); }} />
      </div>
    );
  }

  const flashBox = flash && (
    <div role="status" className="flex items-center gap-2 rounded-md border border-success/30 bg-success-soft px-3 py-2 text-sm text-ink">
      <span className="text-success"><CheckIcon /></span>{flash}
    </div>
  );

  // ----- One device at a time -----
  if (view.mode === "cabinet") {
    const cab: Cabinet | undefined = cabinets.find((c) => c.name === view.cabinet);
    const devs = cab?.devices ?? [];
    const i = Math.min(view.index, Math.max(0, devs.length - 1));
    const current = devs[i];
    const done = devs.filter((d) => deviceState(latest.get(d.id)) !== "unchecked").length;
    return (
      <div className="mx-auto max-w-xl space-y-3 pb-24">
        {header}
        <ProgressBar checked={done} total={devs.length} label={`Cabinet ${view.cabinet}`} />
        <p className="text-xs tabular-nums text-ink-muted">Machine: {prog.checked} of {prog.total} checked</p>
        {flashBox}
        {rejected}
        {current ? (
          <DeviceCard stored={current} latest={latest.get(current.id)} position={`Device ${i + 1} of ${devs.length}`} onRecord={record} />
        ) : (
          <EmptyState title="No PLC devices in this cabinet" body="Add the parts you find here." />
        )}
        <Button className="w-full" onClick={() => setView({ mode: "add", cabinet: view.cabinet === UNASSIGNED ? undefined : view.cabinet })}>Add device to this cabinet</Button>
        {mock}
        <nav aria-label="Device navigation" className="fixed inset-x-0 bottom-0 z-10 border-t border-line bg-surface/95 px-4 py-2 backdrop-blur md:sticky md:rounded-lg md:border">
          <div className="mx-auto grid max-w-xl grid-cols-3 gap-2">
            <Button className="h-12 md:h-10" disabled={i === 0} onClick={() => setView({ ...view, index: i - 1 })}><Chevron left /> Previous</Button>
            <Button className="h-12 md:h-10" onClick={() => setView({ mode: "overview" })}>Cabinets</Button>
            <Button className="h-12 md:h-10" disabled={i >= devs.length - 1} onClick={() => setView({ ...view, index: i + 1 })}>Next <Chevron /></Button>
          </div>
        </nav>
      </div>
    );
  }

  // ----- Overview: cabinets -----
  return (
    <div className="mx-auto max-w-xl space-y-4">
      {header}
      <ProgressBar checked={prog.checked} total={prog.total} label="Machine progress" />
      {flashBox}
      {rejected}
      {devices.error ? <ErrorNotice error={devices.error} /> : !devices.data ? (
        <div aria-label="Loading cabinets" className="space-y-2">{[0, 1].map((k) => <Skeleton key={k} className="h-14 w-full" />)}</div>
      ) : cabinets.length === 0 ? (
        <EmptyState title="No PLC data for this machine" body="Walk the cabinets and add each part you find. Added parts are kept as walkdown observations."
          action={<Button variant="primary" onClick={() => setView({ mode: "add" })}>Add device</Button>} />
      ) : (
        <TapList label="Cabinets and racks">
          {cabinets.map((c) => {
            const checked = c.devices.filter((d) => deviceState(latest.get(d.id)) !== "unchecked").length;
            const complete = c.devices.length > 0 && checked === c.devices.length;
            const first = Math.max(0, nextUnchecked(c.devices, latest, -1));
            return (
              <li key={c.name}>
                <TapRow onClick={() => (c.devices.length ? setView({ mode: "cabinet", cabinet: c.name, index: first }) : setView({ mode: "add", cabinet: c.name }))}
                  title={c.name === UNASSIGNED ? "Unassigned" : c.name}
                  meta={`${c.devices.length} from PLC file${c.added.length ? ` · ${c.added.length} added` : ""}${c.name === UNASSIGNED ? " · no rack in the PLC file" : ""}`}
                  right={complete ? <StateBadge state="confirmed" label="Done" />
                    : <span className="text-xs tabular-nums text-ink-muted">{checked}/{c.devices.length}</span>} />
              </li>
            );
          })}
        </TapList>
      )}
      {prog.wrong + prog.missing > 0 && (
        <p className="text-xs text-ink-muted">
          {prog.wrong > 0 && <><StateBadge state="wrong_part" label={`${prog.wrong} ${STATE_LABEL.wrong_part.toLowerCase()}`} /> </>}
          {prog.missing > 0 && <StateBadge state="missing" label={`${prog.missing} missing`} />}
        </p>
      )}
      <BigButton onClick={() => setView({ mode: "add" })}>Add device</BigButton>
      <BigButton tone="primary" onClick={finish}>Finish walkdown</BigButton>
      {prog.checked < prog.total && <p className="text-xs text-ink-muted">{prog.total - prog.checked} devices not checked yet. You can still finish; unchecked devices stay as they are.</p>}
      {mock}
    </div>
  );
}
