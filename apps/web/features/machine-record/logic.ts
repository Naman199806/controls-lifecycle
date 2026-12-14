/**
 * Completeness of a machine record (brief 197). Pure rules, no AI: nine things a tech needs at 3 a.m. A machine
 * "has" one when a person filled it in. PM plan and spares are links to their own pages, so they are not counted here.
 * Criticality classes follow the app's 1-5 scale (5 is most critical): A = 4-5, B = 3, C = 1-2 or not set.
 */
import type { FaultCodeIn, LineMachineRecord, MachineRecordData } from "./types";

export type SectionId = "nameplate" | "documents" | "fault-codes" | "contacts";
export interface Check { key: string; label: string; section: SectionId; done: boolean; hint: string }
export interface Completeness { done: number; total: number; missing: Check[]; checks: Check[] }
export type CritClass = "A" | "B" | "C";

const has = (v: string | number | null | undefined) => (typeof v === "number" ? true : !!v && v.trim().length > 0);
const hasDoc = (r: MachineRecordData, ...kinds: string[]) => r.documents.some((d) => kinds.includes(d.kind));

export function recordChecks(r: MachineRecordData): Check[] {
  return [
    { key: "vendor-model", label: "Vendor, model and catalog number", section: "nameplate", done: has(r.vendor) && has(r.model) && has(r.catalog_number), hint: "Read it off the nameplate." },
    { key: "serial", label: "Serial number", section: "nameplate", done: has(r.serial_number), hint: "The OEM asks for it on every call." },
    { key: "year-voltage", label: "Year built and voltage", section: "nameplate", done: has(r.year_built) && has(r.voltage), hint: "Both are on the nameplate." },
    { key: "controller", label: "PLC or controller and firmware", section: "nameplate", done: has(r.controller) && has(r.firmware), hint: "Type it in from the PLC's label or your last backup." },
    { key: "manual", label: "A manual", section: "documents", done: hasDoc(r, "manual"), hint: "Link the manual or say where the paper copy is." },
    { key: "wiring", label: "Drawings or wiring diagram", section: "documents", done: hasDoc(r, "drawing", "wiring"), hint: "Electrical drawings are what a controls tech reaches for first." },
    { key: "plc-backup", label: "PLC program backup reference", section: "documents", done: hasDoc(r, "plc_backup"), hint: "Where the latest backup lives (a path or a link). The file stays where it is." },
    { key: "fault-codes", label: "Fault codes", section: "fault-codes", done: r.fault_codes.length > 0, hint: "Add the ones you see most, or import a CSV." },
    { key: "contacts", label: "OEM contact and an internal owner", section: "contacts", done: r.contacts.some((c) => c.role === "oem") && r.contacts.some((c) => c.role === "internal_owner"), hint: "Who to call, and who owns the machine here." },
  ];
}

export function completeness(r: MachineRecordData): Completeness {
  const checks = recordChecks(r);
  return { done: checks.filter((c) => c.done).length, total: checks.length, missing: checks.filter((c) => !c.done), checks };
}

export function critClass(criticality: number | null | undefined): CritClass {
  return criticality != null && criticality >= 4 ? "A" : criticality === 3 ? "B" : "C";
}

export interface LineRow { machineId: string; name: string; cls: CritClass; criticality: number; done: number; total: number; missing: Check[] }
export interface LineCompleteness { done: number; total: number; machines: LineRow[]; complete: number }

/** Per machine and for the line. Critical (class A) machines first, then the least complete, then by name. */
export function lineCompleteness(machines: LineMachineRecord[]): LineCompleteness {
  const rows: LineRow[] = machines.map((m) => {
    const c = completeness(m.record);
    return { machineId: m.machine_id, name: m.name, cls: critClass(m.criticality), criticality: m.criticality ?? 0, done: c.done, total: c.total, missing: c.missing };
  }).sort((a, b) => b.criticality - a.criticality || a.done / a.total - b.done / b.total || a.name.localeCompare(b.name));
  return { done: rows.reduce((n, r) => n + r.done, 0), total: rows.reduce((n, r) => n + r.total, 0), machines: rows, complete: rows.filter((r) => r.done === r.total).length };
}

export const scoreLabel = (name: string, done: number, total: number) => `${name}: ${done} of ${total}`;

/* ---------- fault code CSV ---------- */

export const MAX_CSV_ROWS = 500;
export interface CsvResult { rows: FaultCodeIn[]; errors: string[] }

/** One CSV line into cells; handles "quoted, cells" and doubled quotes. Splits on ',' (or ';' / tab when the header uses it). */
function cells(line: string, sep: string): string[] {
  const out: string[] = [];
  let cur = "", q = false;
  for (let i = 0; i < line.length; i++) {
    const ch = line[i];
    if (q) { if (ch === '"') { if (line[i + 1] === '"') { cur += '"'; i++; } else q = false; } else cur += ch; }
    else if (ch === '"') q = true;
    else if (ch === sep) { out.push(cur.trim()); cur = ""; }
    else cur += ch;
  }
  out.push(cur.trim());
  return out;
}

const HEADS: Record<string, keyof FaultCodeIn> = {
  code: "code", "fault code": "code", fault: "code", meaning: "meaning", description: "meaning", text: "meaning",
  "usual fix": "usual_fix", fix: "usual_fix", usual_fix: "usual_fix", remedy: "usual_fix", action: "usual_fix",
  source: "source", reference: "source",
};

/** Fault codes from CSV text: a header row (code, meaning, usual fix, source in any order) or those four columns in that order. */
export function parseFaultCodesCsv(text: string): CsvResult {
  const lines = text.replace(/^\uFEFF/, "").split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return { rows: [], errors: ["The file is empty."] };
  const sep = [",", ";", "\t"].map((s) => [s, lines[0].split(s).length] as const).sort((a, b) => b[1] - a[1])[0][0];
  const first = cells(lines[0], sep).map((c) => c.toLowerCase());
  const mapped = first.map((c) => HEADS[c]);
  const header = mapped.includes("code") && mapped.includes("meaning");
  const cols: (keyof FaultCodeIn | undefined)[] = header ? mapped : ["code", "meaning", "usual_fix", "source"];
  const body = header ? lines.slice(1) : lines;
  const rows: FaultCodeIn[] = [], errors: string[] = [];
  if (body.length > MAX_CSV_ROWS) errors.push(`Only the first ${MAX_CSV_ROWS} rows are read; split the file to import the rest.`);
  body.slice(0, MAX_CSV_ROWS).forEach((l, i) => {
    const row: Partial<Record<keyof FaultCodeIn, string>> = {};
    cells(l, sep).forEach((v, c) => { const k = cols[c]; if (k && v) row[k] = v; });
    const line = i + (header ? 2 : 1);
    if (!row.code || !row.meaning) { errors.push(`Row ${line}: needs a code and a meaning.`); return; }
    rows.push({ code: row.code.slice(0, 80), meaning: row.meaning.slice(0, 500), usual_fix: row.usual_fix?.slice(0, 1000) ?? null, source: row.source?.slice(0, 300) ?? null });
  });
  return { rows, errors };
}

/** Only fields with a value, so a photo proposal never blanks what a person already typed. */
export function fillBlanks<T extends Record<string, unknown>>(current: T, proposal: Partial<Record<keyof T, string | number | null | undefined>>): Partial<T> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(proposal)) if (v != null && v !== "" && !has(current[k] as string | number | null | undefined)) out[k] = v;
  return out as Partial<T>;
}
