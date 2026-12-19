/** Import from what plants already have (brief 277): the line and machine list from Excel or CSV, people from a CSV or an
 *  Entra ID export, and stop reasons from an existing list. Each goes through the 254 mapping and preview (./mapping.ts);
 *  this file knows the sources and turns confirmed rows into what the API takes. Pure: nothing is sent from here. */
import { PREVIEW_ROWS, SKIP, initialMapping, previewImport, type Mapping, type ParsedFile } from "./mapping";
import type { ImportSource, ImportTarget } from "./types";

const src = (key: string, name: string, target: ImportTarget, file_type: string, mapping: Record<string, string>, how_to_export: string): ImportSource =>
  ({ key, name, group: "plant", target, source_name: name, file_type, sample: `${key}.csv`, headers: Object.keys(mapping), mapping, how_to_export });

export const PLANT_SOURCES: ImportSource[] = [
  src("plant_assets", "Line and machine list (Excel or CSV)", "lines", "Excel or CSV", {
    Station: "station", Machine: "machine", Vendor: "vendor", Model: "model", Category: "category", "Catalog Number": "catalog_number",
    Serial: "serial", "Install Year": "install_year", Criticality: "criticality_class", Bottleneck: "bottleneck",
  }, "Use the asset list you already keep, one machine per row, with the station it sits in. Save it as .xlsx or CSV."),
  src("entra_users", "People from an Entra ID export (CSV)", "people", "CSV", {
    "Display name": "name", "User principal name": "email", Mail: "email", "Job title": "title", Department: "department",
  }, "Entra admin centre, Users, Download users. Delete rows for people who will not use the app before you upload."),
  src("people_csv", "People list (CSV)", "people", "CSV", { Name: "name", Email: "email", "Job title": "title", Department: "department" },
    "Any list with a name and an email per row."),
  src("stop_reason_list", "Stop reasons you already use (Excel or CSV)", "stop_reasons", "Excel or CSV", { Reason: "label", Code: "code", Category: "category" },
    "The list from your MES, HMI or a spreadsheet: one reason per row, with its code if it has one."),
];

export const isExcel = (name: string) => /\.xlsx$/i.test(name);

/** The source's mapping over this file's headers. An Entra export has both a user principal name and a mail column: mail wins, the other is skipped. */
export function sourceMapping(t: ImportSource, headers: string[]): Mapping {
  const m = initialMapping(t, headers);
  if (t.target === "people") {
    const email = headers.filter((h) => m[h] === "email");
    if (email.length > 1) {
      const keep = email.find((h) => /^mail$/i.test(h.trim())) ?? email[0];
      for (const h of email) if (h !== keep) m[h] = SKIP;
    }
  }
  return m;
}

export interface Checked { rows: Record<string, string>[]; rejected: { n: number; problems: string[] }[] }
const MAX_ROWS = 5000;

/** Every row of the file as it would import, with the rows that have a problem set aside (not guessed). Problems are plain words. */
export function checkRows(target: ImportTarget, file: ParsedFile, mapping: Mapping): Checked {
  const all = previewImport(target, file, mapping, MAX_ROWS);
  const out: Checked = { rows: [], rejected: [] };
  const seen = new Set<string>();
  for (const r of all) {
    const problems = [...r.problems, ...extraProblems(target, r.cells)];
    const id = target === "people" ? r.cells.email?.toLowerCase() : target === "lines" ? `${r.cells.station}|${r.cells.machine}`.toLowerCase() : (r.cells.code || r.cells.label || "").toLowerCase();
    if (!problems.length && id && seen.has(id)) problems.push(target === "people" ? `${r.cells.email} appears twice` : `${id.replace("|", " / ")} appears twice`);
    if (problems.length) out.rejected.push({ n: r.n, problems }); else { if (id) seen.add(id); out.rows.push(r.cells); }
  }
  return out;
}

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
function extraProblems(target: ImportTarget, c: Record<string, string>): string[] {
  const p: string[] = [];
  if (target === "people" && c.email && !EMAIL.test(c.email)) p.push(`Email "${c.email}" is not an email address`);
  if (target === "lines") {
    if (c.install_year && !(Number.isInteger(Number(c.install_year)) && Number(c.install_year) >= 1900 && Number(c.install_year) <= 2100)) p.push(`Install year "${c.install_year}" must be a year between 1900 and 2100`);
    if (c.criticality_class && !/^[abc]$/i.test(c.criticality_class)) p.push(`Criticality "${c.criticality_class}" must be A, B or C`);
  }
  return p;
}

export interface LineImportRow {
  station: string; machine: string; vendor?: string; model?: string; category?: string; catalog_number?: string; serial?: string;
  install_year?: number; criticality_class?: "A" | "B" | "C"; bottleneck: boolean;
}
const YES = /^(y|yes|true|1|x|bottleneck)$/i;
/** The body rows of POST /lines/{id}/setup/import. The API accepts 500 rows a call, so they come in batches. */
export function lineBatches(rows: Record<string, string>[], size = 500): LineImportRow[][] {
  const mapped = rows.map((c): LineImportRow => ({
    station: c.station, machine: c.machine, ...(c.vendor && { vendor: c.vendor }), ...(c.model && { model: c.model }),
    ...(c.category && { category: c.category }), ...(c.catalog_number && { catalog_number: c.catalog_number }), ...(c.serial && { serial: c.serial }),
    ...(c.install_year && { install_year: Number(c.install_year) }),
    ...(c.criticality_class && { criticality_class: c.criticality_class.toUpperCase() as "A" | "B" | "C" }), bottleneck: YES.test(c.bottleneck ?? ""),
  }));
  const out: LineImportRow[][] = [];
  for (let i = 0; i < mapped.length; i += size) out.push(mapped.slice(i, i + size));
  return out;
}

/** The plant's own department wording to the app's department keys (rules/access.py). No match means no department, said in the preview. */
const DEPARTMENT_WORDS: [RegExp, string][] = [
  [/maint|reliab|mechanic|electric/i, "maintenance"], [/control|automation|plc|instrument/i, "controls"], [/quality|qa|qc/i, "quality"],
  [/process eng|process/i, "process_engineering"], [/improv|lean|ci\b|six sigma/i, "continuous_improvement"], [/npi|new product/i, "npi"],
  [/leader|plant manag|general manag|director/i, "plant_leadership"], [/produc|operat|manufactur|line/i, "production"],
];
export function departmentKey(text: string | undefined): string | null {
  const t = (text ?? "").trim();
  return t ? DEPARTMENT_WORDS.find(([re]) => re.test(t))?.[1] ?? null : null;
}
export interface PersonPosition { title: string; name: string; email: string; department?: string; plant_id?: string }
/** The body of POST /org/positions for each person (admin only). They are invited afterwards from Onboarding, so nobody is emailed by an import. */
export function personPositions(rows: Record<string, string>[], plantId?: string): PersonPosition[] {
  return rows.map((c) => {
    const dept = departmentKey(c.department);
    return { title: c.title || "Team member", name: c.name, email: c.email.toLowerCase(), ...(dept && { department: dept }), ...(plantId && { plant_id: plantId }) };
  });
}
/** Rows whose department wording matched nothing, so the preview can say so instead of dropping it silently. */
export const unmatchedDepartments = (rows: Record<string, string>[]) => [...new Set(rows.filter((c) => c.department && !departmentKey(c.department)).map((c) => c.department))];

export interface ReasonEntry { label: string; code: string; category: string }
/** The plant's own stop-reason list, tidied: one entry per reason, code and category kept. It is the crosswalk the stops import uses to say
 *  which of their reasons a stop carries; it never decides what a stop was. */
export function reasonList(rows: Record<string, string>[]): ReasonEntry[] {
  return rows.map((c) => ({ label: c.label.replace(/\s+/g, " ").trim(), code: (c.code ?? "").trim(), category: (c.category ?? "").trim() }));
}

export const importCounts = (c: Checked) => ({ ready: c.rows.length, setAside: c.rejected.length, firstProblems: c.rejected.slice(0, PREVIEW_ROWS) });
