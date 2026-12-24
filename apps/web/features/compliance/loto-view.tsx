"use client";
/** Line LOTO log (brief 101): records per machine, a lockout form, and the per-machine energy-source template.
 *  It records what people did at the machine; it never controls equipment. */
import Link from "next/link";
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, EmptyState, Field, Input, Select, cx } from "@/components/ui/primitives";
import { useLoad } from "@/features/plants/use-load";
import { Dialog, ListSkeleton, Notice } from "@/features/tenants/settings-ui";
import type { Machine } from "@/lib/types";
import { getTemplate, listLineLoto, lockOut, putTemplate } from "./api";
import { ENERGY_KINDS, LOTO_STATUS, energyLabel, fmtTime, lockFormError, templateError } from "./logic";
import type { EnergySource, LotoRecord, LotoStatus } from "./types";
import { Needs } from "@/features/write-access/needs";

const enc = encodeURIComponent;

export function LotoStatusBadge({ status }: { status: LotoStatus }) {
  const s = LOTO_STATUS[status];
  return <Badge tone={s.tone}><span aria-hidden className="mr-1">{s.glyph}</span>{s.label}</Badge>;
}

export const NEVER_CONTROLS = "This log records what people did. It never switches, isolates or energises equipment.";

function SourcesList({ sources }: { sources: EnergySource[] }) {
  return (
    <ol className="space-y-1.5">
      {sources.map((s, i) => (
        <li key={i} className="flex gap-2 text-sm">
          <span className="mt-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-surface-sunken px-1 text-xs tabular-nums text-ink-muted">{i + 1}</span>
          <span className="min-w-0">
            <span className="font-medium text-ink">{s.label}</span> <span className="text-xs text-ink-muted">({energyLabel(s.kind)})</span>
            <span className="block text-xs text-ink-muted">Isolate at {s.isolation_point}{s.method ? ` · ${s.method}` : ""}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

const blankSource = (): EnergySource => ({ kind: "electrical", label: "", isolation_point: "", method: "" });

export function TemplateDialog({ machine, initial, open, onClose, onSaved }: {
  machine: Machine; initial: EnergySource[]; open: boolean; onClose: () => void; onSaved: () => void;
}) {
  const [rows, setRows] = useState<EnergySource[]>(initial.length ? initial : [blankSource()]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const invalid = templateError(rows);
  const upd = (i: number, patch: Partial<EnergySource>) => setRows((r) => r.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  return (
    <Dialog open={open} onClose={onClose} title={`Energy sources · ${machine.name}`}
      description="Every source that must be isolated before hands-on work. A lockout copies this list and freezes it on the record.">
      <form className="space-y-3" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) return;
        setBusy(true); setError(null);
        try { await putTemplate(machine.id, { energy_sources: rows, note: null }); onSaved(); onClose(); }
        catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        {rows.map((s, i) => (
          <fieldset key={i} className="grid grid-cols-1 gap-2 rounded-md border border-line p-3 sm:grid-cols-2">
            <legend className="px-1 text-xs font-medium text-ink-muted">Source {i + 1}</legend>
            <Field label="Kind">
              <Select value={s.kind} onChange={(e) => upd(i, { kind: e.target.value as EnergySource["kind"] })}>
                {ENERGY_KINDS.map((k) => <option key={k.value} value={k.value}>{k.label}</option>)}
              </Select>
            </Field>
            <Field label="Name"><Input value={s.label} maxLength={200} onChange={(e) => upd(i, { label: e.target.value })} placeholder="Main disconnect" /></Field>
            <Field label="Isolation point"><Input value={s.isolation_point} maxLength={200} onChange={(e) => upd(i, { isolation_point: e.target.value })} placeholder="Q1, panel +A1" /></Field>
            <Field label="Method and zero-energy check"><Input value={s.method} maxLength={500} onChange={(e) => upd(i, { method: e.target.value })} placeholder="Open, lock, try start" /></Field>
            {rows.length > 1 && <div className="sm:col-span-2"><Button size="sm" variant="ghost" onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>Remove source</Button></div>}
          </fieldset>
        ))}
        <Button size="sm" onClick={() => setRows((r) => [...r, blankSource()])}>Add energy source</Button>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-3">
          {invalid && <span className="mr-auto text-xs text-ink-muted">{invalid}</span>}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid}>{busy ? "Saving…" : "Save energy sources"}</Button>
        </div>
      </form>
    </Dialog>
  );
}

function LockDialog({ machines, open, onClose, onLocked, incidentId }: {
  machines: Machine[]; open: boolean; onClose: () => void; onLocked: (r: LotoRecord) => void; incidentId?: string;
}) {
  const [machineId, setMachineId] = useState(machines[0]?.id ?? "");
  const [reason, setReason] = useState("");
  const [locks, setLocks] = useState([{ person: "", lock_no: "" }]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [editing, setEditing] = useState(false);
  const tpl = useLoad(() => (machineId ? getTemplate(machineId) : Promise.resolve(null)), [machineId]);
  const machine = machines.find((m) => m.id === machineId);
  const invalid = lockFormError(reason, locks) ?? (tpl.data && !tpl.data.exists ? "List this machine's energy sources first." : null);
  const upd = (i: number, patch: Partial<{ person: string; lock_no: string }>) => setLocks((l) => l.map((x, j) => (j === i ? { ...x, ...patch } : x)));

  return (
    <Dialog open={open} onClose={onClose} title="Record a lockout" description={NEVER_CONTROLS}>
      <form className="space-y-4" onSubmit={async (e) => {
        e.preventDefault();
        if (invalid) return;
        setBusy(true); setError(null);
        try {
          const r = await lockOut(machineId, { reason: reason.trim(), incident_id: incidentId ?? null,
            locks: locks.filter((l) => l.person.trim() || l.lock_no.trim()).map((l) => ({ person: l.person.trim(), lock_no: l.lock_no.trim() })) });
          onLocked(r);
        } catch (err) { setError(err); } finally { setBusy(false); }
      }}>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <Field label="Machine">
            <Select value={machineId} onChange={(e) => setMachineId(e.target.value)}>
              {machines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
            </Select>
          </Field>
          <Field label="Reason"><Input value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="Clear infeed jam" autoFocus /></Field>
        </div>
        {incidentId && <Notice tone="info">Linked to the incident you came from.</Notice>}
        <div>
          <div className="mb-1 flex items-center justify-between">
            <span className="text-xs font-medium text-ink">Energy sources to isolate</span>
            {machine && tpl.data && <Needs action="plant_settings.maintenance"><Button size="sm" variant="ghost" onClick={() => setEditing(true)}>{tpl.data.exists ? "Edit list" : "List energy sources"}</Button></Needs>}
          </div>
          {tpl.error != null ? <ErrorNotice error={tpl.error} /> : !tpl.data ? <ListSkeleton rows={2} /> : tpl.data.exists
            ? <div className="rounded-md border border-line bg-surface-sunken px-3 py-2"><SourcesList sources={tpl.data.energy_sources} /></div>
            : <Notice tone="accent">No energy sources listed for this machine yet. List them once; every lockout then starts from that list.</Notice>}
        </div>
        <fieldset>
          <legend className="mb-1 text-xs font-medium text-ink">Padlocks applied</legend>
          <div className="space-y-2">
            {locks.map((l, i) => (
              <div key={i} className="grid grid-cols-[1fr_8rem_auto] gap-2">
                <Input aria-label={`Person ${i + 1}`} value={l.person} maxLength={200} onChange={(e) => upd(i, { person: e.target.value })} placeholder="Who applied it" />
                <Input aria-label={`Lock number ${i + 1}`} value={l.lock_no} maxLength={50} onChange={(e) => upd(i, { lock_no: e.target.value })} placeholder="Lock no." className="font-mono" />
                <Button variant="ghost" aria-label={`Remove padlock ${i + 1}`} disabled={locks.length === 1} onClick={() => setLocks((x) => x.filter((_, j) => j !== i))}>×</Button>
              </div>
            ))}
          </div>
          <Button size="sm" className="mt-2" onClick={() => setLocks((x) => [...x, { person: "", lock_no: "" }])}>Add padlock</Button>
        </fieldset>
        {error != null && <ErrorNotice error={error} />}
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-line pt-3">
          {invalid && <span className="mr-auto text-xs text-ink-muted">{invalid}</span>}
          <Button onClick={onClose}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={busy || !!invalid}>{busy ? "Recording…" : "Record lockout"}</Button>
        </div>
      </form>
      {machine && editing && tpl.data && (
        <TemplateDialog machine={machine} initial={tpl.data.energy_sources} open={editing} onClose={() => setEditing(false)} onSaved={tpl.reload} />
      )}
    </Dialog>
  );
}

const FILTERS: { key: LotoStatus | "all"; label: string }[] = [
  { key: "all", label: "All" }, { key: "locked", label: "Locked out" }, { key: "verified", label: "Verified" }, { key: "released", label: "Released" },
];

/** `machineId` (brief 104): Machine › Maintenance › LOTO shows and records only that machine's lockouts. */
export function LotoLog({ lineId, machines: all, incidentId, machineId }: { lineId: string; machines: Machine[]; incidentId?: string; machineId?: string }) {
  const machines = machineId ? all.filter((m) => m.id === machineId) : all;
  const [status, setStatus] = useState<LotoStatus | "all">("all");
  const [locking, setLocking] = useState(!!incidentId);
  const [created, setCreated] = useState<LotoRecord | null>(null);
  const list = useLoad(async () => {
    const page = await listLineLoto(lineId, status === "all" ? undefined : status);
    return machineId ? { ...page, items: page.items.filter((r) => r.machine_id === machineId) } : page;
  }, [lineId, status, machineId]);
  const names = Object.fromEntries(machines.map((m) => [m.id, m.name]));
  const open = (list.data?.items ?? []).filter((r) => r.status !== "released").length;
  const lockBtn = <Button variant="primary" onClick={() => setLocking(true)} disabled={machines.length === 0}>Record a lockout</Button>;

  return (
    <div className="space-y-4">
      <Notice tone="info">{NEVER_CONTROLS} It supports, and does not replace, your energy-control program and machine-specific procedures.</Notice>
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-4 py-3">
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-ink">Lockout/tagout log</h2>
            <p className="mt-0.5 text-xs text-ink-muted">{open > 0 ? `${open} machine${open === 1 ? "" : "s"} locked out now.` : "No open lockouts."} Lock, verify zero energy, release.</p>
          </div>
          {lockBtn}
        </div>
        <div className="flex gap-2 overflow-x-auto border-b border-line px-4 py-2" role="group" aria-label="Filter by status">
          {FILTERS.map((f) => (
            <button key={f.key} type="button" onClick={() => setStatus(f.key)} aria-pressed={status === f.key}
              className={cx("h-10 shrink-0 rounded-md border px-3 text-sm md:h-8", status === f.key ? "border-accent bg-accent-soft text-ink" : "border-line text-ink-muted hover:bg-surface-sunken")}>
              {f.label}
            </button>
          ))}
        </div>
        <div className="px-4 py-3">
          {created && <div className="mb-3"><Notice tone="success">Lockout recorded on {names[created.machine_id] ?? "the machine"}. Next: verify zero energy before work starts.</Notice></div>}
          {list.error != null ? <ErrorNotice error={list.error} /> : !list.data ? <ListSkeleton rows={4} label="Loading lockouts" /> : list.data.items.length === 0 ? (
            <EmptyState title={status === "all" ? `No lockouts on this ${machineId ? "machine" : "line"} yet` : "No lockouts with this status"}
              body="Record a lockout before hands-on work: which energy sources were isolated, whose padlocks, then the zero-energy check and the release."
              action={status === "all" ? lockBtn : undefined} />
          ) : (
            <ul className="divide-y divide-line">
              {list.data.items.map((r) => (
                <li key={r.id}>
                  <Link href={`/lines/${enc(lineId)}/loto/${enc(r.id)}`} className="-mx-2 flex flex-col gap-1 rounded-md px-2 py-3 hover:bg-surface-sunken sm:flex-row sm:items-center sm:gap-4">
                    <div className="sm:w-48"><LotoStatusBadge status={r.status} /></div>
                    <div className="min-w-0 flex-1">
                      <p className="truncate font-medium text-ink">{names[r.machine_id] ?? "Machine"} · {r.reason}</p>
                      <p className="text-xs text-ink-muted">
                        {r.locks.map((l) => `${l.person} (${l.lock_no})`).join(", ")} · {r.energy_sources.length} energy source{r.energy_sources.length === 1 ? "" : "s"}
                        {r.incident_id ? " · from an incident" : ""}
                      </p>
                    </div>
                    <div className="text-xs tabular-nums text-ink-muted sm:text-right">
                      Locked {fmtTime(r.locked_at)}
                      {r.released_at && <span className="block">Released {fmtTime(r.released_at)}</span>}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      </Card>
      {locking && (
        <LockDialog machines={machines} open={locking} incidentId={incidentId} onClose={() => setLocking(false)}
          onLocked={(r) => { setLocking(false); setCreated(r); setStatus("all"); list.reload(); }} />
      )}
    </div>
  );
}
