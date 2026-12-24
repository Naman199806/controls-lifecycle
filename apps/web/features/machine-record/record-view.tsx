"use client";
/**
 * Machine › Record (brief 197): what a tech needs at 3 a.m. in one place. Nameplate, documents, fault codes, PM plan,
 * spares, contacts and notes, with a completeness score and a "What's missing" list (critical machines first on the
 * line view). Everything is typed, linked or imported by a person. A photo of the nameplate may propose text, but
 * nothing is saved until the person presses Save. Nothing is read from a PLC and nothing here says a part is safe.
 */
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { ErrorNotice } from "@/components/ui/error-notice";
import { Answer } from "@/components/ui/page-parts";
import { Badge, Button, Card, CardHeader, EmptyState, Field, Input, Select, Table, Td, Th } from "@/components/ui/primitives";
import { readNameplate } from "@/lib/api";
import { listMachines } from "@/features/plants/api";
import { SkeletonRows } from "@/features/plants/skeleton-list";
import type { Line, Machine } from "@/lib/types";
import { addDocument, copyRecordFrom, getRecord, importFaultCodes, listRecordChanges, removeDocument, removeFaultCode, saveRecord } from "./api";
import { LineRecordProgress } from "./line-progress";
import { completeness, fillBlanks, parseFaultCodesCsv, scoreLabel } from "./logic";
import type { Contact, ContactRole, DocKind, FaultCodeIn, MachineRecordData, RecordChange } from "./types";
import { goToSection, useYourName } from "./use-your-name";
import { Needs } from "@/features/write-access/needs";

const DOC_LABEL: Record<DocKind, string> = { manual: "Manual", drawing: "Drawing", wiring: "Wiring diagram", plc_backup: "PLC program backup", photo: "Photo", other: "Other" };
const ROLE_LABEL: Record<ContactRole, string> = { oem: "OEM", integrator: "Integrator", internal_owner: "Internal owner", other: "Other" };
const err = (e: unknown) => (e instanceof Error ? e.message : "That did not work. Try again.");

function Section({ id, title, subtitle, children }: { id: string; title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <Card id={`record-${id}`} aria-label={title} className="scroll-mt-20">
      <CardHeader title={title} subtitle={subtitle} />
      <div className="space-y-3 p-4">{children}</div>
    </Card>
  );
}

export function MachineRecord({ machine, line }: { machine: Machine; line: Line }) {
  const [rec, setRec] = useState<MachineRecordData | null>(null);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [version, setVersion] = useState(0);
  const [yourName, setYourName] = useYourName();
  const [note, setNote] = useState<{ tone: "ok" | "bad"; text: string } | null>(null);

  useEffect(() => {
    let live = true;
    getRecord(machine.id).then((r) => { if (live) setRec(r); }, (e) => { if (live) setLoadError(e); });
    return () => { live = false; };
  }, [machine.id]);
  // A link from the line view or "What's missing" (#record-documents) lands on that section.
  useEffect(() => {
    if (rec && window.location.hash.startsWith("#record-")) goToSection(window.location.hash.slice("#record-".length));
  }, [rec === null]); // eslint-disable-line react-hooks/exhaustive-deps

  const apply = useCallback((r: MachineRecordData, text: string) => { setRec(r); setVersion((v) => v + 1); setNote({ tone: "ok", text }); }, []);
  const run = useCallback(async (fn: () => Promise<MachineRecordData | void>, done: string) => {
    try { const r = await fn(); if (r) apply(r, done); else { setRec(await getRecord(machine.id)); setVersion((v) => v + 1); setNote({ tone: "ok", text: done }); } }
    catch (e) { setNote({ tone: "bad", text: err(e) }); }
  }, [apply, machine.id]);

  if (loadError != null) return <ErrorNotice error={loadError} />;
  if (!rec) return <SkeletonRows rows={6} label="Loading the machine record" />;
  const c = completeness(rec);

  return (
    <div className="space-y-4 pb-8">
      <Answer tone={c.missing.length ? "neutral" : "good"} source="Counted from what people have entered; nothing is read from the PLC.">
        <span data-testid="record-score">{scoreLabel(machine.name, c.done, c.total)}</span>
        {c.missing.length ? ` Fill the ${c.missing.length} below to finish this machine.` : " This record is complete."}
      </Answer>

      <div className="flex flex-wrap items-end gap-3">
        <div className="w-full max-w-xs">
          <Field label="Your name" hint="Shown in the change log next to what you change. Kept in this browser.">
            <Input value={yourName} onChange={(e) => setYourName(e.target.value)} autoComplete="name" />
          </Field>
        </div>
        {note && <p role="status" className={note.tone === "ok" ? "text-sm text-success" : "text-sm text-danger"}>{note.text}</p>}
      </div>

      <Card aria-label="What's missing">
        <CardHeader title="What's missing" subtitle={c.missing.length ? "Each one takes you to the field." : undefined} />
        <div className="p-4">
          {c.missing.length === 0 ? <p className="text-sm text-ink-muted">Nothing is missing.</p> : (
            <ul className="grid gap-2 sm:grid-cols-2">
              {c.missing.map((m) => (
                <li key={m.key}>
                  <a href={`#record-${m.section}`} onClick={(e) => { e.preventDefault(); goToSection(m.section); }}
                    className="flex min-h-11 w-full flex-col items-start rounded-md border border-line px-3 py-2 text-left hover:bg-surface-sunken focus-visible:outline-2 focus-visible:outline-accent">
                    <span className="text-sm font-medium text-ink">{m.label}</span>
                    <span className="text-xs text-ink-muted">{m.hint}</span>
                  </a>
                </li>
              ))}
            </ul>)}
        </div>
      </Card>

      <Needs action="plant_settings.maintenance" block><NameplateSection key={`np-${rec.updated_at ?? ""}-${rec.vendor}-${rec.firmware}`} rec={rec} onSave={(patch) => run(() => saveRecord(machine.id, patch, yourName), "Nameplate saved.")} /></Needs>
      <Needs action="plant_settings.maintenance" block><DocumentsSection rec={rec} onAdd={(b) => run(() => addDocument(machine.id, b, yourName), "Document added.")} onRemove={(id) => run(async () => { await removeDocument(machine.id, id, yourName); }, "Document removed.")} machineId={machine.id} /></Needs>
      <Needs action="plant_settings.maintenance" block><FaultCodesSection rec={rec}
        onImport={async (items) => { try { const r = await importFaultCodes(machine.id, items, yourName); apply(r.record, `${r.added} added, ${r.updated} updated.`); } catch (e) { setNote({ tone: "bad", text: err(e) }); } }}
        onRemove={(id) => run(async () => { await removeFaultCode(machine.id, id, yourName); }, "Fault code removed.")} /></Needs>

      <Section id="pm-spares" title="PM plan and spares" subtitle="These live on their own pages; the record links to them.">
        <ul className="grid gap-2 sm:grid-cols-3">
          <li><Link className="block rounded-md border border-line px-3 py-2 text-sm hover:bg-surface-sunken" href={`/machines/${encodeURIComponent(machine.id)}/pm`}>PM plan for this machine</Link></li>
          <li><Link className="block rounded-md border border-line px-3 py-2 text-sm hover:bg-surface-sunken" href={`/machines/${encodeURIComponent(machine.id)}/parts`}>Parts and spares</Link></li>
          <li><Link className="block rounded-md border border-line px-3 py-2 text-sm hover:bg-surface-sunken" href={`/machines/${encodeURIComponent(machine.id)}/manuals`}>Manuals (upload and search)</Link></li>
        </ul>
      </Section>

      <Needs action="plant_settings.maintenance" block><ContactsSection key={`ct-${rec.contacts.length}-${rec.updated_at ?? ""}`} rec={rec} onSave={(contacts) => run(() => saveRecord(machine.id, { contacts }, yourName), "Contacts saved.")} /></Needs>
      <Needs action="plant_settings.maintenance" block><NotesSection key={`nt-${rec.updated_at ?? ""}`} rec={rec} onSave={(notes) => run(() => saveRecord(machine.id, { notes }, yourName), "Notes saved.")} /></Needs>
      <Needs action="plant_settings.maintenance" block><TwinSection machine={machine} line={line} onCopy={(src) => run(() => copyRecordFrom(machine.id, src, yourName), "Copied. Check the serial number and year: they are not copied.")} /></Needs>
      <ChangesSection machineId={machine.id} version={version} />
      <LineRecordProgress lineId={line.id} lineName={line.name} currentMachineId={machine.id} version={version} />
    </div>
  );
}

/* ---------- Nameplate ---------- */

type Form = { vendor: string; model: string; catalog_number: string; serial_number: string; year_built: string; voltage: string; controller: string; firmware: string };
const toForm = (r: MachineRecordData): Form => ({ vendor: r.vendor ?? "", model: r.model ?? "", catalog_number: r.catalog_number ?? "", serial_number: r.serial_number ?? "", year_built: r.year_built ? String(r.year_built) : "", voltage: r.voltage ?? "", controller: r.controller ?? "", firmware: r.firmware ?? "" });
const FIELDS: [keyof Form, string][] = [["vendor", "Vendor"], ["model", "Model"], ["catalog_number", "Catalog number"], ["serial_number", "Serial number"], ["year_built", "Year built"], ["voltage", "Voltage"], ["controller", "PLC or controller"], ["firmware", "Firmware"]];

function NameplateSection({ rec, onSave }: { rec: MachineRecordData; onSave: (p: Partial<MachineRecordData>) => void }) {
  const [form, setForm] = useState<Form>(toForm(rec));
  const [proposal, setProposal] = useState<Partial<Form> | null>(null);
  const [reading, setReading] = useState(false);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const [nothing, setNothing] = useState(false);
  const set = (k: keyof Form, v: string) => { setNothing(false); setForm((f) => ({ ...f, [k]: v })); };
  const yearOk = form.year_built === "" || (/^\d{4}$/.test(form.year_built) && +form.year_built >= 1950 && +form.year_built <= 2100);

  async function onPhoto(file: File | undefined) {
    if (!file) return;
    setReading(true); setPhotoError(null); setProposal(null);
    try {
      const p = await readNameplate(file);
      setProposal({ vendor: p.manufacturer ?? "", catalog_number: p.catalog_number ?? "", serial_number: p.serial_number ?? "", firmware: p.firmware ?? "", voltage: p.voltage ?? "" });
    } catch { setPhotoError("Could not read that photo. Type the fields instead, or try a clearer photo."); }
    finally { setReading(false); }
  }

  function save() {
    const patch: Record<string, string | number | null> = {};
    for (const [k] of FIELDS) {
      const v = form[k].trim();
      const before = toForm(rec)[k];
      if (v === before) continue;
      patch[k] = k === "year_built" ? (v ? Number(v) : null) : (v || null);
    }
    if (Object.keys(patch).length) { setNothing(false); onSave(patch as Partial<MachineRecordData>); } else setNothing(true);
  }

  return (
    <Section id="nameplate" title="Nameplate" subtitle="Type it in from the machine. A photo can suggest text; you check it and save.">
      <div className="rounded-md border border-dashed border-line-strong p-3">
        <Field label="Photo of the nameplate" hint="The photo only suggests text. Nothing is saved until you press Save.">
          <input type="file" accept="image/*" capture="environment" aria-label="Nameplate photo" onChange={(e) => onPhoto(e.target.files?.[0])}
            className="block w-full text-sm file:mr-3 file:min-h-10 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3" />
        </Field>
        {reading && <p role="status" className="mt-2 text-sm text-ink-muted">Reading the photo…</p>}
        {photoError && <p role="alert" className="mt-2 text-sm text-danger">{photoError}</p>}
        {proposal && (
          <div className="mt-2 text-sm" role="region" aria-label="Suggested from the photo">
            <p className="font-medium text-ink">Suggested from the photo <Badge tone="info">check every one</Badge></p>
            <ul className="mt-1 grid gap-x-4 sm:grid-cols-2">
              {FIELDS.filter(([k]) => proposal[k]).map(([k, label]) => <li key={k}><span className="text-ink-muted">{label}:</span> {proposal[k]}</li>)}
            </ul>
            <div className="mt-2 flex flex-wrap gap-2">
              <Button size="sm" onClick={() => { setForm((f) => ({ ...f, ...fillBlanks(f, proposal) })); setProposal(null); }}>Fill the empty fields</Button>
              <Button size="sm" variant="ghost" onClick={() => setProposal(null)}>Ignore</Button>
            </div>
          </div>)}
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        {FIELDS.map(([k, label]) => (
          <Field key={k} label={label}>
            <Input value={form[k]} onChange={(e) => set(k, e.target.value)} inputMode={k === "year_built" ? "numeric" : undefined} maxLength={k === "year_built" ? 4 : 120} />
          </Field>))}
      </div>
      {!yearOk && <p role="alert" className="text-sm text-danger">Year built is a four-digit year, 1950 or later.</p>}
      <Button variant="primary" disabled={!yearOk} onClick={save}>Save nameplate</Button>
      {nothing && <p role="status" className="text-sm text-ink-muted">Nothing to save: no field has changed.</p>}
      {rec.updated_at && <p className="text-xs text-ink-muted">Last changed {new Date(rec.updated_at).toLocaleDateString("en-US", { dateStyle: "medium" })}{rec.updated_by_name ? ` by ${rec.updated_by_name}` : ""}.</p>}
    </Section>
  );
}

/* ---------- Documents ---------- */

function DocumentsSection({ rec, machineId, onAdd, onRemove }: { rec: MachineRecordData; machineId: string; onAdd: (b: { kind: DocKind; title: string; link?: string; reference?: string }) => void; onRemove: (id: string) => void }) {
  const [kind, setKind] = useState<DocKind>("manual");
  const [title, setTitle] = useState("");
  const [where, setWhere] = useState("");
  const isLink = /^(https?:\/\/|\/)/i.test(where.trim());
  const ok = title.trim() && where.trim();
  return (
    <Section id="documents" title="Documents" subtitle="Manuals, drawings, wiring and where the PLC program backup lives. Links and references only; the files are not read here.">
      {rec.documents.length === 0 ? <p className="text-sm text-ink-muted">No documents yet.</p> : (
        <ul className="divide-y divide-line rounded-md border border-line" aria-label="Documents">
          {rec.documents.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
              <Badge tone={d.kind === "plc_backup" ? "info" : "neutral"}>{DOC_LABEL[d.kind]}</Badge>
              {d.link ? <a className="font-medium text-accent-strong hover:underline" href={d.link} target="_blank" rel="noopener noreferrer">{d.title}</a> : <span className="font-medium">{d.title}</span>}
              {d.reference && <span className="text-xs text-ink-muted">{d.reference}</span>}
              <Button size="sm" variant="ghost" className="ml-auto" aria-label={`Remove ${d.title}`} onClick={() => onRemove(d.id)}>Remove</Button>
            </li>))}
        </ul>)}
      <form className="grid gap-3 sm:grid-cols-[10rem_1fr_1fr_auto] sm:items-end" onSubmit={(e) => { e.preventDefault(); if (!ok) return; onAdd({ kind, title: title.trim(), ...(isLink ? { link: where.trim() } : { reference: where.trim() }) }); setTitle(""); setWhere(""); }}>
        <Field label="Kind"><Select value={kind} onChange={(e) => setKind(e.target.value as DocKind)} aria-label="Document kind">{(Object.keys(DOC_LABEL) as DocKind[]).map((k) => <option key={k} value={k}>{DOC_LABEL[k]}</option>)}</Select></Field>
        <Field label="Title"><Input value={title} onChange={(e) => setTitle(e.target.value)} aria-label="Document title" /></Field>
        <Field label="Link or where it is" hint="https://… or a folder, cabinet or server path"><Input value={where} onChange={(e) => setWhere(e.target.value)} aria-label="Document link or location" /></Field>
        <Button type="submit" disabled={!ok}>Add document</Button>
      </form>
      <p className="text-xs text-ink-muted">To upload a manual so it can be searched, use <Link className="underline" href={`/machines/${encodeURIComponent(machineId)}/manuals`}>Manuals</Link>.</p>
    </Section>
  );
}

/* ---------- Fault codes ---------- */

function FaultCodesSection({ rec, onImport, onRemove }: { rec: MachineRecordData; onImport: (items: FaultCodeIn[]) => Promise<void>; onRemove: (id: string) => void }) {
  const [one, setOne] = useState({ code: "", meaning: "", usual_fix: "", source: "" });
  const [csv, setCsv] = useState<{ rows: FaultCodeIn[]; errors: string[]; name: string } | null>(null);
  async function pick(file: File | undefined) {
    if (!file) return;
    if (file.size > 1_000_000) { setCsv({ rows: [], errors: ["That file is over 1 MB. Split it and import in parts."], name: file.name }); return; }
    setCsv({ ...parseFaultCodesCsv(await file.text()), name: file.name });
  }
  return (
    <Section id="fault-codes" title="Fault codes" subtitle="Code, what it means, the usual fix and where that came from (a manual page or a person).">
      {rec.fault_codes.length === 0 ? <p className="text-sm text-ink-muted">No fault codes yet.</p> : (
        <div className="overflow-x-auto">
          <Table aria-label="Fault codes">
            <thead><tr><Th>Code</Th><Th>Meaning</Th><Th>Usual fix</Th><Th>Source</Th><Th><span className="sr-only">Remove</span></Th></tr></thead>
            <tbody>{rec.fault_codes.map((f) => (
              <tr key={f.id}><Td><span className="font-mono">{f.code}</span></Td><Td>{f.meaning}</Td><Td>{f.usual_fix ?? ""}</Td><Td>{f.source ?? ""}</Td>
                <Td><Button size="sm" variant="ghost" aria-label={`Remove fault code ${f.code}`} onClick={() => onRemove(f.id)}>Remove</Button></Td></tr>))}</tbody>
          </Table>
        </div>)}
      <form className="grid gap-3 sm:grid-cols-2" onSubmit={async (e) => { e.preventDefault(); if (!one.code.trim() || !one.meaning.trim()) return; await onImport([{ code: one.code.trim(), meaning: one.meaning.trim(), usual_fix: one.usual_fix.trim() || null, source: one.source.trim() || null }]); setOne({ code: "", meaning: "", usual_fix: "", source: "" }); }}>
        <Field label="Code"><Input value={one.code} onChange={(e) => setOne({ ...one, code: e.target.value })} aria-label="Fault code" maxLength={80} /></Field>
        <Field label="Meaning"><Input value={one.meaning} onChange={(e) => setOne({ ...one, meaning: e.target.value })} aria-label="Fault meaning" maxLength={500} /></Field>
        <Field label="Usual fix"><Input value={one.usual_fix} onChange={(e) => setOne({ ...one, usual_fix: e.target.value })} aria-label="Usual fix" maxLength={1000} /></Field>
        <Field label="Source" hint="Manual page, OEM call, who told you"><Input value={one.source} onChange={(e) => setOne({ ...one, source: e.target.value })} aria-label="Fault code source" maxLength={300} /></Field>
        <div><Button type="submit" disabled={!one.code.trim() || !one.meaning.trim()}>Add fault code</Button></div>
      </form>
      <div className="rounded-md border border-dashed border-line-strong p-3">
        <Field label="Import fault codes from a CSV file" hint="Columns: code, meaning, usual fix, source (a header row is optional). Up to 500 rows. Codes already there are updated.">
          <input type="file" accept=".csv,text/csv,text/plain" aria-label="Fault codes CSV" onChange={(e) => { void pick(e.target.files?.[0]); e.target.value = ""; }}
            className="block w-full text-sm file:mr-3 file:min-h-10 file:rounded-md file:border file:border-line-strong file:bg-surface file:px-3" />
        </Field>
        {csv && (
          <div className="mt-2 text-sm" role="region" aria-label="CSV preview">
            <p className="font-medium">{csv.name}: {csv.rows.length} fault code{csv.rows.length === 1 ? "" : "s"} ready to import.</p>
            {csv.errors.length > 0 && <ul className="mt-1 list-disc pl-5 text-danger">{csv.errors.slice(0, 5).map((m) => <li key={m}>{m}</li>)}{csv.errors.length > 5 && <li>and {csv.errors.length - 5} more.</li>}</ul>}
            <div className="mt-2 flex gap-2">
              <Button size="sm" variant="primary" disabled={!csv.rows.length} onClick={async () => { await onImport(csv.rows); setCsv(null); }}>Import {csv.rows.length}</Button>
              <Button size="sm" variant="ghost" onClick={() => setCsv(null)}>Cancel</Button>
            </div>
          </div>)}
      </div>
    </Section>
  );
}

/* ---------- Contacts ---------- */

function ContactsSection({ rec, onSave }: { rec: MachineRecordData; onSave: (c: Contact[]) => void }) {
  const [rows, setRows] = useState<Contact[]>(rec.contacts);
  const upd = (i: number, p: Partial<Contact>) => setRows((r) => r.map((c, j) => (j === i ? { ...c, ...p } : c)));
  return (
    <Section id="contacts" title="Contacts" subtitle="Who to call: the OEM, the integrator, and who owns this machine here.">
      {rows.length === 0 && <p className="text-sm text-ink-muted">No contacts yet.</p>}
      {rows.map((c, i) => (
        <div key={i} className="grid gap-2 sm:grid-cols-[10rem_1fr_1fr_1fr_auto] sm:items-end">
          <Field label="Role"><Select value={c.role} onChange={(e) => upd(i, { role: e.target.value as ContactRole })} aria-label={`Contact ${i + 1} role`}>{(Object.keys(ROLE_LABEL) as ContactRole[]).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}</Select></Field>
          <Field label="Name"><Input value={c.name} onChange={(e) => upd(i, { name: e.target.value })} aria-label={`Contact ${i + 1} name`} maxLength={120} /></Field>
          <Field label="Phone"><Input value={c.phone ?? ""} onChange={(e) => upd(i, { phone: e.target.value })} aria-label={`Contact ${i + 1} phone`} inputMode="tel" maxLength={60} /></Field>
          <Field label="Email"><Input value={c.email ?? ""} onChange={(e) => upd(i, { email: e.target.value })} aria-label={`Contact ${i + 1} email`} type="email" maxLength={160} /></Field>
          <Button size="sm" variant="ghost" aria-label={`Remove contact ${i + 1}`} onClick={() => setRows((r) => r.filter((_, j) => j !== i))}>Remove</Button>
        </div>))}
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => setRows((r) => [...r, { role: r.some((c) => c.role === "oem") ? "internal_owner" : "oem", name: "", phone: "", email: "" }])} disabled={rows.length >= 20}>Add contact</Button>
        <Button variant="primary" disabled={rows.some((c) => !c.name.trim())} onClick={() => onSave(rows.map((c) => ({ role: c.role, name: c.name.trim(), phone: c.phone?.trim() || null, email: c.email?.trim() || null })))}>Save contacts</Button>
      </div>
    </Section>
  );
}

/* ---------- Notes, twin, changes ---------- */

function NotesSection({ rec, onSave }: { rec: MachineRecordData; onSave: (n: string | null) => void }) {
  const [text, setText] = useState(rec.notes ?? "");
  return (
    <Section id="notes" title="Notes" subtitle="Anything the next person should know about this machine.">
      <textarea aria-label="Notes" value={text} onChange={(e) => setText(e.target.value)} maxLength={4000} rows={4}
        className="w-full rounded-md border border-line-strong bg-surface px-3 py-2 text-sm" />
      <Button onClick={() => onSave(text.trim() || null)} disabled={text.trim() === (rec.notes ?? "")}>Save notes</Button>
    </Section>
  );
}

function TwinSection({ machine, line, onCopy }: { machine: Machine; line: Line; onCopy: (sourceId: string) => void }) {
  const [others, setOthers] = useState<Machine[] | null>(null);
  const [src, setSrc] = useState("");
  useEffect(() => { let live = true; listMachines(line.id).then((m) => { if (live) setOthers(m.filter((x) => x.id !== machine.id)); }, () => { if (live) setOthers([]); }); return () => { live = false; }; }, [line.id, machine.id]);
  return (
    <Section id="twin" title="Copy from an identical machine" subtitle="Brings across vendor, model, catalog number, voltage, controller, firmware, contacts, documents and fault codes. Not the serial number, year or notes.">
      {others && others.length === 0 ? <p className="text-sm text-ink-muted">No other machine on {line.name} to copy from.</p> : (
        <div className="flex flex-wrap items-end gap-3">
          <div className="w-full max-w-xs"><Field label="Copy from"><Select value={src} onChange={(e) => setSrc(e.target.value)} aria-label="Copy the record from"><option value="">Choose a machine</option>{(others ?? []).map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</Select></Field></div>
          <Button disabled={!src} onClick={() => { onCopy(src); setSrc(""); }}>Copy record</Button>
        </div>)}
    </Section>
  );
}

const KIND_NOTE: Record<string, string> = { firmware: "firmware", plc_program: "PLC program" };

function ChangesSection({ machineId, version }: { machineId: string; version: number }) {
  const [list, setList] = useState<RecordChange[] | null>(null);
  useEffect(() => { let live = true; listRecordChanges(machineId).then((r) => { if (live) setList(r); }, () => { if (live) setList([]); }); return () => { live = false; }; }, [machineId, version]);
  return (
    <Section id="changes" title="Changes to this record" subtitle="Who changed what, and when. Firmware and PLC program changes also show in What changed.">
      {!list ? <SkeletonRows rows={2} label="Loading changes" /> : list.length === 0 ? <EmptyState title="No changes yet" body="Edits to this record are listed here." /> : (
        <ol className="space-y-1.5 text-sm" aria-label="Record changes">
          {list.slice(0, 15).map((c) => (
            <li key={c.id}>
              <time dateTime={c.changed_at} className="text-xs tabular-nums text-ink-muted">{new Date(c.changed_at).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" })}</time>{" "}
              <span className="font-medium">{c.changed_by_name ?? "Someone"}</span> changed {c.field.replace(/_/g, " ")}
              {c.old_value || c.new_value ? <>: <span className="text-ink-muted">{c.old_value ?? "empty"}</span> → {c.new_value ?? "empty"}</> : null}
              {KIND_NOTE[c.kind] && <> <Badge tone="info">{KIND_NOTE[c.kind]}</Badge></>}
            </li>))}
        </ol>)}
    </Section>
  );
}
