"use client";
/** Step 3: machines per station (brief 196): name, vendor (full names), model, catalog number (normalized by the
 *  server), serial, install year, criticality A/B/C. A station can hold several machines. Moving a machine keeps its id. */
import { useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Badge, Button, Card, CardHeader, Field, Input, Select } from "@/components/ui/primitives";
import { addMachine, getSetup, updateMachine } from "./api";
import { CLASS_LABEL } from "./logic";
import type { Klass, MachineDraft, Setup, SetupMachine, SetupStation } from "./types";
import { StepFooter } from "./wizard-bits";

const VENDORS = ["Rockwell Automation", "Siemens", "Mitsubishi Electric", "Schneider Electric", "ABB", "FANUC", "Krones AG", "Sidel Group", "Atlas Copco"];

interface Form { name: string; station_id: string; vendor: string; model: string; catalog_number: string; serial: string; install_year: string; criticality_class: "" | Klass }
const blank = (station_id: string): Form => ({ name: "", station_id, vendor: "", model: "", catalog_number: "", serial: "", install_year: "", criticality_class: "" });
const fromMachine = (m: SetupMachine, station_id: string): Form => ({ name: m.name, station_id, vendor: m.vendor ?? "", model: m.model ?? "", catalog_number: m.catalog_number ?? "", serial: m.serial ?? "", install_year: m.install_year ? String(m.install_year) : "", criticality_class: m.criticality_class ?? "" });

function MachineForm({ stations, initial, submit, cancel, label }: {
  stations: SetupStation[]; initial: Form; submit: (f: Form) => Promise<void>; cancel?: () => void; label: string;
}) {
  const [f, setF] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const set = (p: Partial<Form>) => setF((c) => ({ ...c, ...p }));
  const year = f.install_year.trim();
  return (
    <form className="space-y-3" onSubmit={async (e) => {
      e.preventDefault();
      if (!f.name.trim()) { setProblem("Name the machine."); return; }
      if (year && !(Number.isInteger(Number(year)) && Number(year) >= 1900 && Number(year) <= 2100)) { setProblem("Install year: 1900 to 2100."); return; }
      setProblem(null); setBusy(true); setError(null);
      try { await submit(f); if (!cancel) setF(blank(f.station_id)); } catch (err) { setError(err); } finally { setBusy(false); }
    }}>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Machine name" hint={problem ?? undefined}><Input className="h-10" value={f.name} onChange={(e) => set({ name: e.target.value })} placeholder="Filler 1" aria-invalid={!!problem} /></Field>
        <Field label="Vendor" hint="Full name, e.g. Rockwell Automation">
          <Input className="h-10" list="setup-vendors" value={f.vendor} onChange={(e) => set({ vendor: e.target.value })} placeholder="Siemens" />
        </Field>
        <Field label="Model"><Input className="h-10" value={f.model} onChange={(e) => set({ model: e.target.value })} placeholder="ControlLogix L61" /></Field>
        <Field label="Catalog number" hint="Tidied for you (1756-l61 becomes 1756-L61)"><Input className="h-10 font-mono" value={f.catalog_number} onChange={(e) => set({ catalog_number: e.target.value })} placeholder="1756-L61" /></Field>
        <Field label="Serial number"><Input className="h-10 font-mono" value={f.serial} onChange={(e) => set({ serial: e.target.value })} /></Field>
        <Field label="Install year"><Input className="h-10" inputMode="numeric" value={f.install_year} onChange={(e) => set({ install_year: e.target.value })} placeholder="2014" /></Field>
        <Field label="Criticality" hint="How much the line suffers when it fails">
          <Select className="h-10" value={f.criticality_class} onChange={(e) => set({ criticality_class: e.target.value as Form["criticality_class"] })}>
            <option value="">Choose…</option>
            {(Object.keys(CLASS_LABEL) as Klass[]).map((k) => <option key={k} value={k}>{CLASS_LABEL[k]}</option>)}
          </Select>
        </Field>
        {cancel && (
          <Field label="Station"><Select className="h-10" value={f.station_id} onChange={(e) => set({ station_id: e.target.value })}>
            {stations.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
          </Select></Field>
        )}
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" variant="primary" className="min-h-11 md:min-h-0" disabled={busy}>{busy ? "Saving…" : label}</Button>
        {cancel && <Button className="min-h-11 md:min-h-0" onClick={cancel}>Cancel</Button>}
      </div>
      {error != null && <ErrorNotice error={error} />}
    </form>
  );
}

const draft = (f: Form): MachineDraft => ({
  name: f.name.trim(), station_id: f.station_id, vendor: f.vendor.trim() || null, model: f.model.trim() || null,
  catalog_number: f.catalog_number.trim() || null, serial: f.serial.trim() || null,
  install_year: f.install_year.trim() ? Number(f.install_year) : null, criticality_class: f.criticality_class || null,
});

function Row({ m, station, stations, reload }: { m: SetupMachine; station: string; stations: SetupStation[]; reload: () => Promise<void> }) {
  const [editing, setEditing] = useState(false);
  if (editing) {
    return (
      <li className="rounded-md border border-accent-strong bg-surface px-3 py-3">
        <MachineForm stations={stations} initial={fromMachine(m, m.station_id ?? stations[0]?.id ?? "")} label="Save machine" cancel={() => setEditing(false)}
          submit={async (f) => { const d = draft(f); await updateMachine(m.id, d); await reload(); setEditing(false); }} />
      </li>
    );
  }
  const detail = [m.vendor, m.model, m.catalog_number, m.serial && `serial ${m.serial}`, m.install_year && `installed ${m.install_year}`].filter(Boolean).join(" · ");
  return (
    <li className="flex flex-wrap items-center gap-2 rounded-md border border-line bg-surface px-3 py-2" data-testid="machine-row">
      <span className="font-medium text-ink">{m.name}</span>
      {m.criticality_class && <Badge tone={m.criticality_class === "A" ? "danger" : "neutral"}>Criticality {m.criticality_class}</Badge>}
      <span className="min-w-0 flex-1 truncate text-xs text-ink-muted" title={detail}>{detail || `No details yet (${station})`}</span>
      <Button size="sm" className="min-h-10" onClick={() => setEditing(true)} aria-label={`Edit ${m.name}`}>Edit</Button>
    </li>
  );
}

export function MachinesStep({ setup, onSaved, goto }: { setup: Setup; onSaved: (s: Setup) => void; goto: (n: number) => void }) {
  const [adding, setAdding] = useState<string | null>(setup.stations.length === 1 ? setup.stations[0].id : null);
  const reload = async () => onSaved(await getSetup(setup.line_id));
  if (setup.stations.length === 0) {
    return <div className="space-y-4"><p className="text-sm text-ink-muted">Machines sit on stations. Add your stations first.</p><StepFooter back onBack={() => goto(2)} /></div>;
  }
  return (
    <div className="space-y-5">
      <datalist id="setup-vendors">{VENDORS.map((v) => <option key={v} value={v} />)}</datalist>
      <p className="text-sm text-ink-muted">Add the machines on each station. A station can have several. Vendor, model and criticality on every machine make the stops and spares pages useful.</p>
      {setup.unassigned.length > 0 && (
        <Card>
          <CardHeader title="Machines not on a station" subtitle="Move each onto a station (Edit, then choose the station)." />
          <ul className="space-y-2 px-4 py-3">{setup.unassigned.map((m) => <Row key={m.id} m={m} station="no station" stations={setup.stations} reload={reload} />)}</ul>
        </Card>
      )}
      {setup.stations.map((st, i) => (
        <Card key={st.id}>
          <CardHeader title={<span>{i + 1}. {st.name}{st.is_bottleneck && <span className="ml-2"><Badge tone="accent">Bottleneck</Badge></span>}</span>}
            subtitle={`${st.machines.length} ${st.machines.length === 1 ? "machine" : "machines"}`}
            actions={adding !== st.id ? <Button size="sm" className="min-h-10 md:min-h-0" onClick={() => setAdding(st.id)} aria-label={`Add a machine to ${st.name}`}>Add machine</Button> : undefined} />
          <div className="space-y-2 px-4 py-3">
            {st.machines.length > 0 && <ul className="space-y-2">{st.machines.map((m) => <Row key={m.id} m={m} station={st.name} stations={setup.stations} reload={reload} />)}</ul>}
            {st.machines.length === 0 && adding !== st.id && <p className="text-sm text-ink-muted">No machines here yet.</p>}
            {adding === st.id && (
              <div className="rounded-md border border-line bg-surface-sunken px-3 py-3">
                <MachineForm stations={setup.stations} initial={blank(st.id)} label={`Add to ${st.name}`}
                  submit={async (f) => { await addMachine(setup.line_id, draft(f)); await reload(); }} />
                {st.machines.length > 0 && <Button className="mt-2 min-h-10" onClick={() => setAdding(null)}>Done adding</Button>}
              </div>
            )}
          </div>
        </Card>
      ))}
      <StepFooter back onBack={() => goto(2)} next onNext={() => goto(4)} nextLabel="Continue to people" />
    </div>
  );
}
