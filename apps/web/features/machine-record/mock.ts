/** Offline machine records (no API configured): the same shapes the API returns, kept for the session. Synthetic
 *  data only; nothing here reads a PLC. The rules for what a good record is stay in ./logic. */
import type { Contact, DocKind, FaultCodeIn, FaultCodesResult, MachineRecordData, RecordChange, RecordPatch } from "./types";

interface Db { records: Map<string, MachineRecordData>; changes: Map<string, RecordChange[]>; seq: number }
let db: Db | null = null;

function state(): Db {
  if (db) return db;
  const now = new Date().toISOString();
  db = { records: new Map(), changes: new Map(), seq: 0 };
  db.records.set("mach-filler", {
    machine_id: "mach-filler", vendor: "Krones", model: "Modulfill", catalog_number: "MF-4412", serial_number: null, year_built: 2016,
    voltage: "480 V", controller: "ControlLogix 5580", firmware: null,
    contacts: [{ role: "oem", name: "Krones service desk", phone: "555-0142" }], notes: "Infeed star wheel is the usual suspect.",
    updated_by_name: "Erin Walsh", updated_at: now,
    documents: [{ id: "d-1", kind: "manual", title: "Operator manual", link: "https://example.com/filler-manual.pdf", created_at: now, added_by_name: "Erin Walsh" }],
    fault_codes: [
      { id: "f-1", code: "F-231", meaning: "Infeed jam", usual_fix: "Clean the infeed photo-eye, then reset", source: "Manual p.88" },
      { id: "f-2", code: "F-310", meaning: "Capper torque high", usual_fix: "Check the chuck for wear", source: "Erin Walsh" },
    ],
  });
  db.changes.set("mach-filler", [{ id: "c-1", kind: "nameplate", field: "vendor", old_value: null, new_value: "Krones", changed_by_name: "Erin Walsh", changed_at: now }]);
  return db;
}

export function resetMock(): void { db = null; }

const blank = (id: string): MachineRecordData => ({ machine_id: id, contacts: [], documents: [], fault_codes: [] });
const clone = <T,>(x: T): T => JSON.parse(JSON.stringify(x)) as T;
const nid = (p: string) => `${p}-${++state().seq}-${Math.random().toString(36).slice(2, 6)}`;

function log(id: string, kind: string, field: string, old: unknown, next: unknown, who?: string | null): void {
  const d = state();
  const list = d.changes.get(id) ?? [];
  list.unshift({ id: nid("c"), kind, field, old_value: old == null ? null : String(old), new_value: next == null ? null : String(next), changed_by_name: who ?? null, changed_at: new Date().toISOString() });
  d.changes.set(id, list);
}

const KIND: Record<string, string> = { firmware: "firmware", controller: "plc_program", notes: "notes" };

export function getRecord(id: string): MachineRecordData {
  const d = state();
  if (!d.records.has(id)) d.records.set(id, blank(id));
  return clone(d.records.get(id)!);
}

export function patchRecord(id: string, patch: RecordPatch, who?: string | null): MachineRecordData {
  getRecord(id);
  const r = state().records.get(id)!;
  for (const [k, v] of Object.entries(patch) as [keyof RecordPatch, unknown][]) {
    const cur = r[k];
    if (JSON.stringify(cur ?? null) === JSON.stringify(v ?? null)) continue;
    if (k === "contacts") log(id, "contact", "contacts", `${r.contacts.length} contacts`, `${(v as Contact[]).length} contacts`, who);
    else log(id, KIND[k] ?? "nameplate", k, cur, v, who);
    (r as unknown as Record<string, unknown>)[k] = v === "" ? null : v;
  }
  r.updated_by_name = who ?? null;
  r.updated_at = new Date().toISOString();
  return clone(r);
}

export function addDocument(id: string, body: { kind: DocKind; title: string; link?: string | null; reference?: string | null }, who?: string | null): MachineRecordData {
  getRecord(id);
  const r = state().records.get(id)!;
  r.documents.push({ id: nid("d"), kind: body.kind, title: body.title, link: body.link || null, reference: body.reference || null, added_by_name: who ?? null, created_at: new Date().toISOString() });
  log(id, body.kind === "plc_backup" ? "plc_program" : "document", body.kind, null, body.title, who);
  return clone(r);
}

export function removeDocument(machineId: string, docId: string, who?: string | null): void {
  const r = state().records.get(machineId);
  const d = r?.documents.find((x) => x.id === docId);
  if (!r || !d) return;
  r.documents = r.documents.filter((x) => x.id !== docId);
  log(machineId, d.kind === "plc_backup" ? "plc_program" : "document", d.kind, d.title, null, who);
}

export function upsertFaultCodes(id: string, items: FaultCodeIn[], who?: string | null): FaultCodesResult {
  getRecord(id);
  const r = state().records.get(id)!;
  let added = 0, updated = 0;
  for (const it of items) {
    const hit = r.fault_codes.find((c) => c.code.toLowerCase() === it.code.toLowerCase());
    if (hit) { Object.assign(hit, it); updated++; } else { r.fault_codes.push({ id: nid("f"), ...it }); added++; }
  }
  r.fault_codes.sort((a, b) => a.code.localeCompare(b.code));
  if (added || updated) log(id, "fault_code", "fault_codes", null, `${added} added, ${updated} updated`, who);
  return { added, updated, record: clone(r) };
}

export function removeFaultCode(machineId: string, codeId: string, who?: string | null): void {
  const r = state().records.get(machineId);
  const c = r?.fault_codes.find((x) => x.id === codeId);
  if (!r || !c) return;
  r.fault_codes = r.fault_codes.filter((x) => x.id !== codeId);
  log(machineId, "fault_code", "fault_codes", c.code, null, who);
}

/** Same rule as the API: vendor, model, catalog number, voltage, controller, firmware, contacts, documents and fault
 *  codes come across; serial number, year and notes never do; the target's own fault codes win. */
export function copyRecord(id: string, sourceId: string, who?: string | null): MachineRecordData {
  const src = getRecord(sourceId);
  getRecord(id);
  const patch: RecordPatch = {};
  for (const k of ["vendor", "model", "catalog_number", "voltage", "controller", "firmware"] as const) if (src[k]) patch[k] = src[k];
  if (src.contacts.length) patch.contacts = src.contacts;
  patchRecord(id, patch, who);
  const r = state().records.get(id)!;
  for (const d of src.documents) if (!r.documents.some((x) => x.kind === d.kind && x.title.toLowerCase() === d.title.toLowerCase())) addDocument(id, d, who);
  upsertFaultCodes(id, src.fault_codes.filter((c) => !r.fault_codes.some((x) => x.code.toLowerCase() === c.code.toLowerCase())), who);
  log(id, "copy", "copied_from", null, sourceId, who);
  return clone(r);
}

export function listChanges(id: string): RecordChange[] { return clone(state().changes.get(id) ?? []); }
